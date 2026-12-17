"""Reconcile Copilot CLI's cumulative session metrics with its durable per-call receipts.
"""

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from harnesslog._lift import json_integer, to_utc
from harnesslog.tree import SessionModelUsage

COUNTERS = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")
type SourceSequence = tuple[str, int]


def _counts(usage: dict) -> Counter[str]:
    return Counter({
        field: count for field in COUNTERS
        if (count := json_integer(usage.get(field))) is not None and count >= 0
    })


def _cache_tokens(counts: Counter[str]) -> int:
    return counts["cacheReadTokens"] + counts["cacheWriteTokens"]


def _time(at: str | None) -> datetime | None:
    if isinstance(at, str):
        try:
            return to_utc(at)
        except ValueError:
            return None
    return None


def _source_sequence(usage: dict) -> SourceSequence | None:
    accounting = usage.get("accounting")
    if isinstance(accounting, dict):
        source = accounting.get("sourceSessionId")
        sequence = json_integer(accounting.get("sequence"))
        if isinstance(source, str) and source and sequence is not None:
            return source, sequence
    return None


def _sum_metrics(entries: Iterable[tuple[object, Any]]) -> dict[str, Counter[str]]:
    totals: dict[str, Counter[str]] = {}
    for model, metric in entries:
        if not isinstance(model, str) or not model.strip() or not isinstance(metric, dict):
            continue
        usage = metric.get("usage")
        observations = totals.setdefault(model, Counter())
        if isinstance(usage, dict):
            observations.update(_counts(usage))
    return totals


def _model_metrics(data: dict) -> dict[str, Counter[str]]:
    # Model, provider and agent breakdowns overlap. Read one complete model
    # view, grouping providers only when the producer supplies that view alone.
    for metrics in (data.get("accountingSnapshot"), data):
        if not isinstance(metrics, dict):
            continue
        by_model = metrics.get("modelMetrics")
        if isinstance(by_model, dict):
            totals = _sum_metrics(by_model.items())
            if any(totals.values()):
                return totals
        providers = metrics.get("providerModelMetrics")
        if isinstance(providers, list):
            entries = ((p.get("modelId"), p.get("metrics")) for p in providers if isinstance(p, dict))
            totals = _sum_metrics(entries)
            if any(totals.values()):
                return totals
    return {}


@dataclass
class Receipt:
    position: int
    at: str | None
    sequence: SourceSequence | None
    tool_id: str | None
    model: str | None
    counts: Counter[str]


@dataclass
class _Snapshot:
    time: datetime | None
    position: int
    totals: dict[str, Counter[str]]
    watermarks: dict[str, int]
    complete_watermarks: bool
    tool_ids: set[str]

    def covers(self, receipt: Receipt) -> bool:
        if receipt.tool_id is not None and receipt.tool_id in self.tool_ids:
            return True
        if receipt.sequence is not None:
            source, number = receipt.sequence
            if number <= self.watermarks.get(source, 0):
                return True
            if self.complete_watermarks:
                return False
        # Legacy records have no sequence watermark. Copilot stamps the event
        # when it records it in this session. Equal timestamps retain file order.
        stamp = _time(receipt.at)
        if self.time is not None and stamp is not None and stamp != self.time:
            return stamp < self.time
        return receipt.position < self.position

    def superseded_by(self, marks: dict[str, int] | None, stamp: datetime | None) -> bool:
        if marks is not None and any(marks.get(k, 0) < n for k, n in self.watermarks.items()):
            return False
        if marks is not None and self.complete_watermarks and marks != self.watermarks:
            return True
        return stamp is None or self.time is None or stamp >= self.time

    def unclaimed(self, field: str, known: dict[str | None, Counter[str]], cache_only: Counter[str | None]) -> int:
        """What each model reported for ``field`` beyond what its identifiable receipts claim."""
        return sum(max(0, _reported(counts, field) - _claimed(model, field, known, cache_only))
                   for model, counts in self.totals.items())


def _reported(counts: Counter[str], field: str) -> int:
    if field == "inputTokens" and field not in counts:
        return _cache_tokens(counts)
    return counts[field]


def _claimed(model: str, field: str, known: dict[str | None, Counter[str]], cache_only: Counter[str | None]) -> int:
    claimed = known.get(model, Counter())[field]
    if field == "inputTokens":
        claimed += cache_only[model]
    return claimed


def _fill_unpublished(published: Counter[str], receipts: Counter[str], cache_only_input: int) -> Counter[str]:
    """``published`` with each field it lacks taken from the receipts it covers; a published value wins."""
    filled = published.copy()
    for field, value in receipts.items():
        if field in filled:
            continue
        if field == "inputTokens":
            value = max(value + cache_only_input, _cache_tokens(filled))
        filled[field] = value
    return filled


def _sum_disjoint_periods(periods: Iterable[tuple[str, Counter[str]]]) -> dict[str, Counter[str]]:
    """Each model's periods summed, a period lacking input adding its cache tokens to any measured input."""
    totals: dict[str, Counter[str]] = {}
    cache_only_input: Counter[str] = Counter()
    for model, counts in periods:
        totals.setdefault(model, Counter()).update(counts)
        if "inputTokens" not in counts:
            cache_only_input[model] += _cache_tokens(counts)
    for model, floor in cache_only_input.items():
        if "inputTokens" in totals[model]:
            totals[model]["inputTokens"] += floor
    return totals


class CopilotAccounting:
    """Keep one root accounting snapshot and the receipts it does not yet cover."""

    def __init__(self):
        self._receipts: list[Receipt] = []
        self._seen: set[SourceSequence | str] = set()
        self._tool_ids: set[str] = set()
        self._snapshot: _Snapshot | None = None

    def observe(self, usage: dict, at: str | None, event_id: object, *, tool_id: str | None = None) -> Receipt | None:
        """Return this receipt, or None for a redelivery."""
        sequence = _source_sequence(usage)
        identity = sequence or (event_id if isinstance(event_id, str) and event_id else None)
        # A metered tool operation can be resent under a newer accounting sequence.
        repeated = identity in self._seen or tool_id in self._tool_ids
        if identity is not None:
            self._seen.add(identity)
        if tool_id is not None:
            self._tool_ids.add(tool_id)
        if repeated:
            return None
        observed = _counts(usage)
        model = usage.get("model")
        receipt = Receipt(len(self._receipts), at, sequence, tool_id,
                          model if isinstance(model, str) and model.strip() else None, observed)
        self._receipts.append(receipt)
        return receipt

    def checkpoint(self, data: dict, at: str | None) -> None:
        totals = _model_metrics(data)
        if not totals:
            return
        raw_marks = data.get("usageAccountingWatermarks")
        marks = ({k: v for k, v in raw_marks.items() if json_integer(v) is not None and v >= 0}
                 if isinstance(raw_marks, dict) else None)
        stamp = _time(at)
        prior = self._snapshot
        if prior and not prior.superseded_by(marks, stamp):
            return
        ids = data.get("toolUsageRequestIds")
        tool_ids = {key for key in ids if isinstance(key, str)} if isinstance(ids, list) else set()
        # A later legacy snapshot may omit identities. It still includes the
        # cumulative charges already proven by an earlier checkpoint.
        if prior:
            tool_ids.update(prior.tool_ids)
        floors = marks if marks is not None else (prior.watermarks if prior else {})
        self._snapshot = _Snapshot(stamp, len(self._receipts), totals, floors, marks is not None, tool_ids)

    def billed_model(self, receipt: Receipt) -> tuple[str | None, bool]:
        """A covered receipt follows its snapshot's model keys when identifiable."""
        snapshot = self._snapshot
        if snapshot is None or not snapshot.covers(receipt):
            return receipt.model, False
        if receipt.model in snapshot.totals:
            return receipt.model, True
        if len(snapshot.totals) == 1:
            return next(iter(snapshot.totals)), True
        return None, True

    def _covered_counts(self) -> tuple[dict[str | None, Counter[str]], Counter[str | None]]:
        totals: dict[str | None, Counter[str]] = {}
        cache_only: Counter[str | None] = Counter()
        for receipt in self._receipts:
            model, covered = self.billed_model(receipt)
            if covered and receipt.counts:
                totals.setdefault(model, Counter()).update(receipt.counts)
                if "inputTokens" not in receipt.counts:
                    cache_only[model] += _cache_tokens(receipt.counts)
        return totals, cache_only

    def unallocated(self) -> Counter[str]:
        """Minimum extra usage proven by receipts that could belong to several snapshot models."""
        snapshot = self._snapshot
        if snapshot is None or len(snapshot.totals) < 2:
            return Counter()
        known, cache_only = self._covered_counts()
        ambiguous = known.pop(None, Counter())
        if cache_only[None]:
            ambiguous["inputTokens"] += cache_only[None]
        for field, observed in ambiguous.items():
            if all(field in counts for counts in snapshot.totals.values()):
                ambiguous[field] = 0
            else:
                ambiguous[field] = max(0, observed - snapshot.unclaimed(field, known, cache_only))
        return ambiguous

    def _uncovered_periods(self) -> Iterator[tuple[str, Counter[str]]]:
        snapshot = self._snapshot
        for receipt in self._receipts:
            if receipt.model and receipt.counts and (snapshot is None or not snapshot.covers(receipt)):
                yield receipt.model, receipt.counts

    def totals(self) -> list[SessionModelUsage]:
        periods: list[tuple[str, Counter[str]]] = []
        if snapshot := self._snapshot:
            known, cache_only = self._covered_counts()
            periods += [(model, _fill_unpublished(published, known.get(model, Counter()), cache_only[model]))
                        for model, published in snapshot.totals.items()]
        periods += self._uncovered_periods()
        return [SessionModelUsage(model, c.get("inputTokens"), c.get("outputTokens"),
                                  c.get("cacheReadTokens"), c.get("cacheWriteTokens"))
                for model, c in _sum_disjoint_periods(periods).items()]
