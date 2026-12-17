#!/usr/bin/env bash
# DESC: Lint without edits, tests, then specs/ (the gate CI runs; the parity lane is separate: ./dev parity)
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    bash "$PROJECT_ROOT/scripts/lint.sh" --check
    step "Tests"
    run_uv pytest tests/ -q -n 4 > /dev/null 2>&1 && ok || { fail; run_uv pytest tests/ -q -n 4; exit 1; }
    check_specs
    echo -e "\n${GREEN}All checks passed${NC}"
}

main "$@"
