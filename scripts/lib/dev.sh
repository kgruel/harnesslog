#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if [ -t 1 ]; then
    RED=$'\033[0;31m'
    GREEN=$'\033[0;32m'
    YELLOW=$'\033[0;33m'
    BOLD=$'\033[1m'
    NC=$'\033[0m'
else
    RED='' GREEN='' YELLOW='' BOLD='' NC=''
fi

ok()   { echo -e "${GREEN}ok${NC}"; }
fail() { echo -e "${RED}failed${NC}"; }
step() { printf "%s... " "$1"; }

# CI sets UV_PYTHON to the matrix cell's Python (setup-uv's python-version). Locally it is unset,
# so 3.12 runs. No --no-sync: a fresh CI checkout has no environment until uv run makes one.
run_uv() {
    uv run --python "${UV_PYTHON:-3.12}" "$@"
}

# The spock that CI installs. tests/test_workflows.py checks ci.yml pins the same version.
SPOCK_VERSION=0.13.0

# Run the models in specs/, or say plainly that they did not run. Under CI (CI is set) a missing
# spock fails the check: CI installs spock, so a skip there would hide a broken install.
check_specs() {
    compgen -G "$PROJECT_ROOT/specs/*.spock" > /dev/null || return 0
    if ! command -v spock > /dev/null 2>&1; then
        if [ -n "${CI:-}" ]; then
            echo -e "${RED}specs: spock not installed, and CI must run them${NC}"
            exit 1
        fi
        echo -e "${YELLOW}specs: skipped, spock not installed${NC} (cargo install spock-cli --version $SPOCK_VERSION --locked)"
        return 0
    fi
    local found
    found="$(spock --version 2>/dev/null | awk '{print $2}')"
    if [ "$found" != "$SPOCK_VERSION" ]; then
        echo -e "${YELLOW}specs: spock $found here, CI runs $SPOCK_VERSION${NC}"
    fi
    step "Specs"
    spock test "$PROJECT_ROOT/specs/" > /dev/null 2>&1 && ok || { fail; spock test "$PROJECT_ROOT/specs/"; exit 1; }
}
