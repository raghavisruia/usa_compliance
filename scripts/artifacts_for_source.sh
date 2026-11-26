#!/usr/bin/env bash
# List every data row, code path, test and golden file of one source (MNT-04).
# Usage: scripts/artifacts_for_source.sh <SRC-ID>
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec python3 -I "$HERE/artifacts.py" "$@"
