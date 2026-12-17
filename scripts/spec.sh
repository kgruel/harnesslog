#!/usr/bin/env bash
# DESC: Run the formal models in specs/ with spock
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    if ! command -v spock > /dev/null 2>&1; then
        echo "spock not installed: cargo install spock-cli --version $SPOCK_VERSION --locked" >&2
        exit 1
    fi
    spock test specs/ "$@"
}

main "$@"
