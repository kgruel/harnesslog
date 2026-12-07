#!/usr/bin/env bash
# DESC: The parity lane: the library against siftd's adapters (needs SIFTD_SRC and FROZEN)
# Usage: SIFTD_SRC=<siftd checkout> FROZEN=<frozen snapshot> ./dev parity [pytest args...]
#
# Builds (once) a Python with siftd installed from SIFTD_SRC, offline and not
# editable, at $PARITY_VENV (default .parity-venv), then runs tests/parity with
# SIFTD_PYTHON pointing at it. The siftd checkout is only read. The siftd
# process gets a fresh HOME and XDG directories under $TMPDIR. The report goes
# to $PARITY_REPORT when set.
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    : "${SIFTD_SRC:?set SIFTD_SRC to a siftd checkout}"
    : "${FROZEN:?set FROZEN to a frozen snapshot (with sources/)}"
    local venv="${PARITY_VENV:-$PROJECT_ROOT/.parity-venv}"
    if [ ! -x "$venv/bin/python" ]; then
        step "Parity venv"
        { UV_OFFLINE=1 uv venv -q --python 3.12 "$venv" && \
          UV_OFFLINE=1 uv pip install -q --python "$venv/bin/python" "$SIFTD_SRC"; } && ok || { fail; exit 1; }
    fi
    SIFTD_PYTHON="$venv/bin/python" run_uv pytest tests/parity -q -s -p no:xdist "$@"
}

main "$@"
