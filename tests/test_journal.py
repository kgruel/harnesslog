"""``harnesslog._journal``: rows as lines that only grow at the end. The model is a dict of what each row says."""

from __future__ import annotations

import json

from hypothesis import given
from hypothesis import strategies as st

from harnesslog import Line, _journal, said_again, split_lines

_names = st.sampled_from(["entries/7", "entries/70", "tasks/9", "documents/3.9", 'odd/"\\ü'])
_conversation = st.one_of(st.none(), st.integers(1, 2), st.just("namespace:x"))
_record = st.one_of(st.none(), st.builds(lambda text: json.dumps({"said": text}, ensure_ascii=False), st.text(max_size=5)))
_rows = st.dictionaries(_names, st.tuples(_conversation, _record))
#: What a journal goes through: a capture of the rows as they are then, or lines of it erased.
_life = st.lists(st.one_of(_rows, st.sets(st.integers(1, 12), min_size=1, max_size=4)), max_size=8)


def _lines(rows: dict) -> list[tuple[str, bytes]]:
    return [(name, _journal.row_line(name, conversation, {}, record)) for name, (conversation, record) in rows.items()]


def _live(life: list) -> tuple[list[Line], dict, set[str]]:
    """The journal after ``life``, the rows at its last capture, and those whose last line was erased."""
    journal: list[Line] = []
    rows: dict = {}
    erased: set[str] = set()
    for step in life:
        if isinstance(step, set):
            named = {name: _last(journal, line) for name, line in _lines(rows)}
            gone = {n for n in step if n <= len(journal) and not (journal[n - 1].data or b"").startswith(b'{"captured"')}
            erased |= {name for name, n in named.items() if n in gone}
            journal = [Line(line.n, line.offset, None) if line.n in gone else line for line in journal]
            continue
        erased = {name for name in erased if step.get(name) == rows[name]}
        rows = step
        added, held = split_lines(_journal.additions(_lines(rows), journal, left_out={"x": len(journal)}), first=len(journal) + 1)
        assert held == b""
        assert len([1 for line in added if b'{"captured"' in (line.data or b"")]) == bool(added)
        journal += added
    return journal, rows, erased


def _last(journal: list[Line], line: bytes) -> int | None:
    return max((held.n for held in journal if held.data == line), default=None)


@given(_life)
def test_the_last_line_of_each_row_says_what_the_row_does(life):
    journal, rows, erased = _live(life)
    found = _journal.read(journal)
    assert {name: line.data for name, line in found.rows.items()} == {
        name: line for name, line in _lines(rows) if name not in erased}
    assert found.others == []
    assert sorted(line.n for line in [*found.rows.values(), *found.superseded, *found.captured]) == [
        line.n for line in journal if line.data is not None]


@given(_life)
def test_nothing_new_adds_nothing_and_a_changed_row_adds_its_line_alone(life):
    journal, rows, erased = _live(life)
    assert _journal.additions(_lines(rows), journal, left_out={"x": -1}) == b""
    for name in rows:
        changed = {**rows, name: (1, '{"said":"something else"}')}
        added, _ = split_lines(_journal.additions(_lines(changed), journal))
        assert [line.data for line in added[:-1]] == [line for of, line in _lines(changed) if of == name]


@given(_rows, st.integers(0, 6), _rows)
def test_a_journal_whose_last_lines_are_lost_is_made_whole(rows, kept, later):
    """The rows came in and the line that names them did not: they are known by what they say."""
    journal, _ = split_lines(_journal.additions(_lines(rows), ()))
    torn = journal[:min(kept, max(len(journal) - 1, 0))]
    there = {name for name, line in _lines(later) if line in {line.data for line in torn}}
    added, _ = split_lines(_journal.additions(_lines(later), torn), first=len(torn) + 1)
    assert [line.data for line in added[:-1]] == [line for name, line in _lines(later) if name not in there]
    assert {name: line.data for name, line in _journal.read([*torn, *added]).rows.items()} == dict(_lines(later))


@given(_life, st.lists(_rows, max_size=4))
def test_what_was_erased_from_one_journal_is_found_in_another(life, elsewhere):
    journal, _, _ = _live(life)
    copy, _, _ = _live([*(step for step in life if not isinstance(step, set)), *elsewhere])
    whole, _, _ = _live([step for step in life if not isinstance(step, set)])
    lost = [line.n for line in journal if line.data is None]
    assert said_again(whole, copy) == []
    assert [line.data for line in whole if line.n not in lost] == [line.data for line in journal if line.data is not None]
    texts = {whole[n - 1].data for n in lost}
    assert {line.data for line in copy if line.n in said_again(journal, copy)} == texts


_soup = st.one_of(
    st.binary(max_size=20), st.sampled_from([b'{"row":"entries/7","conversation":1,', b'{"row":"\\u12","conversation":null}']),
    st.builds(lambda said: json.dumps({"captured": said}, separators=(",", ":")).encode(), st.recursive(
        st.one_of(st.none(), st.integers(), st.sampled_from(["entries/7", "ab"])), lambda inner: st.lists(inner, max_size=3))),
)


@given(st.lists(st.one_of(st.none(), _soup), max_size=8))
def test_any_lines_at_all_are_sorted_each_once(datas):
    lines = [Line(n, None, None if data is None else data.replace(b"\n", b"") + b"\n") for n, data in enumerate(datas, 1)]
    found = _journal.read(lines)
    assert sorted(line.n for line in [*found.rows.values(), *found.superseded, *found.captured, *found.others]) == [
        line.n for line in lines if line.data is not None]
    _journal.additions(_lines({"entries/7": (1, None)}), lines)
