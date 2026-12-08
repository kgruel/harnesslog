#!/usr/bin/env bash
# DESC: Run ty type checker + ruff linter (with autofix)
# Usage: ./dev lint
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"

    step "Types"
    run_uv ty check --error-on-warning src/ > /dev/null 2>&1 && ok || { fail; run_uv ty check --error-on-warning src/; exit 1; }

    step "Ruff"
    run_uv ruff check src/ tests/ examples/ --fix > /dev/null 2>&1 && ok || { fail; run_uv ruff check src/ tests/ examples/; exit 1; }
}

main "$@"
