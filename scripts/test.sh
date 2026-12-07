#!/usr/bin/env bash
# DESC: Run the default test suite (pytest passthrough; at most 4 workers)
# Usage: ./dev test [pytest args...]
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    if [ $# -eq 0 ]; then
        run_uv pytest tests/ -q -n 4
    else
        run_uv pytest tests/ "$@"
    fi
}

main "$@"
