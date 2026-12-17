#!/usr/bin/env bash
# DESC: Run ty type checker + ruff linter (with autofix; --check edits nothing)
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    local fix=(--fix)
    if [ "${1:-}" = "--check" ]; then
        fix=()
    fi

    step "Types"
    run_uv ty check --error-on-warning src/ > /dev/null 2>&1 && ok || { fail; run_uv ty check --error-on-warning src/; exit 1; }

    step "Ruff"
    run_uv ruff check src/ tests/ examples/ ${fix[@]+"${fix[@]}"} > /dev/null 2>&1 && ok || { fail; run_uv ruff check src/ tests/ examples/; exit 1; }
}

main "$@"
