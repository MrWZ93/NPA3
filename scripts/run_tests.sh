#!/usr/bin/env bash
# PYTHON=path/to/venv/bin/python scripts/run_tests.sh [--synthetic] [path[::test] ...] [pytest options...]
# Default collection keeps the original external-data availability check.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
python=$(command -v "${PYTHON:-python3}") || { echo 'Set PYTHON to the venv interpreter' >&2; exit 1; }
case "$python" in /*) ;; *) python="$PWD/$python" ;; esac
targets=()
synthetic=0
if [[ ${1:-} == --synthetic ]]; then
    synthetic=1
    shift
fi
# Resolve leading paths before changing directories. Leave option values untouched.
while (( $# )); do
    case "$1" in
        -*) break ;;
        /*) targets+=("$1") ;;
        *) targets+=("$root/$1") ;;
    esac
    shift
done
if (( ${#targets[@]} == 0 )); then
    targets=("$root/tests")
fi
if (( synthetic )); then
    set -- "--ignore=$root/tests/test_realdata_0072.py" "$@"
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/npa-tests.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
export HOME="$work/home" NPA_CONFIG_DIR="$work/config" MPLCONFIGDIR="$work/mpl"
export QT_QPA_PLATFORM=offscreen PYTHONPATH="$root" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$HOME" "$NPA_CONFIG_DIR" "$MPLCONFIGDIR"
cd "$work"
"$python" -m pytest --import-mode=importlib -o "cache_dir=$work/cache" "${targets[@]}" "$@"
