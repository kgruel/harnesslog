#!/usr/bin/env bash
# DESC: Lint + test + formal specs (the gate; the parity lane is separate: ./dev parity)
# Usage: ./dev check
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    bash "$PROJECT_ROOT/scripts/lint.sh"
    step "Tests"
    run_uv pytest tests/ -q -n 4 > /dev/null 2>&1 && ok || { fail; run_uv pytest tests/ -q -n 4; exit 1; }
    if command -v spock >/dev/null 2>&1; then
        step "Specs"
        spock test specs/ > /dev/null 2>&1 && ok || { fail; spock test specs/; exit 1; }
    fi
    echo -e "\n${GREEN}All checks passed${NC}"
}

main "$@"
