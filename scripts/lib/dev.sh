#!/usr/bin/env bash
# lib/dev.sh - Shared helpers for dev scripts
# Usage: source "$(dirname "$0")/lib/dev.sh"

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# Colors (disabled if not a terminal)
if [ -t 1 ]; then
    RED=$'\033[0;31m'
    GREEN=$'\033[0;32m'
    BOLD=$'\033[1m'
    NC=$'\033[0m'
else
    RED='' GREEN='' BOLD='' NC=''
fi

ok()   { echo -e "${GREEN}ok${NC}"; }
fail() { echo -e "${RED}failed${NC}"; }
step() { printf "%s... " "$1"; }

# Run a command in the project's environment
run_uv() {
    uv run --python 3.12 "$@"
}
