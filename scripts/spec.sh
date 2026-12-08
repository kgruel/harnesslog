#!/usr/bin/env bash
# DESC: Run formal protocol model checks in specs/ (requires spock)
# Usage: ./dev spec [spock args...]
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    if ! command -v spock >/dev/null 2>&1; then
        echo "spock not installed (cargo install --locked spock-cli)" >&2
        exit 1
    fi
    spock test specs/ "$@"
}

main "$@"
