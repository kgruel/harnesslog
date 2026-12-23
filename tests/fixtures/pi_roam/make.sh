#!/usr/bin/env bash
# Records the pi_roam goldens anew: runs sessions.ts with the Pi Roam installed for this user (its own node, esbuild
# and packages), writes each session's committed rows as tests/fixtures/adapters/pi_roam/<case>/setup.sql, and what
# the decoder makes of them as expected.json. Read the difference before you keep it: a few times and the cut-off
# answer's length differ from run to run. It starts no Pi. The goldens were recorded with Pi Roam 1.10.0, and a later
# one may need sessions.ts changed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
installed=${PI_INSTALL:-$HOME/.local/share/pi/install}
packages=$(ls -d "$installed"/pi-roam/*/node_modules | tail -1)
bin=$(ls -d "$installed"/node/*/bin | tail -1)
roam=$packages/@earendil-works/pi-roam
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
ln -s "$packages" "$work/node_modules"
cp "$here/sessions.ts" "$work/"
(cd "$work" && "$bin/esbuild" sessions.ts --bundle --platform=node --format=esm --log-level=warning \
    '--external:@earendil-works/*' "--alias:roam-plugins=$roam/plugins" "--alias:roam-dist=$roam/dist" --outfile=sessions.mjs)
(cd "$work" && timeout 120 "$bin/node" sessions.mjs "$work/out")
cd "$here/../../.."
uv run python - "$work/out" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "tests")
from _golden import collapse

from harnesslog import assemble, open_file
from harnesslog._wal import committed_image, open_image
from harnesslog.decoders.pi_roam import HARNESS

for case in ("turns", "subagents", "contexts", "cut_off"):
    store = Path(sys.argv[1]) / case / "store.sqlite"
    conn = open_image(committed_image(store))
    target = Path("tests/fixtures/adapters/pi_roam") / case
    target.mkdir(parents=True, exist_ok=True)
    (target / "setup.sql").write_text("\n".join(conn.iterdump()) + "\n")
    tree = [collapse(conversation) for conversation in assemble(open_file(HARNESS, store)).conversations]
    (target / "expected.json").write_text(json.dumps(tree, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
PY
