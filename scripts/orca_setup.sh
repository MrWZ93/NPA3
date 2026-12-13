#!/usr/bin/env bash
# Setup for a new Orca worktree (run by orca.yaml scripts.setup, or by hand).
#
# Links ./venv to a shared development environment built from the pinned
# requirements files. The environment lives in a per-user cache, keyed by the
# Python version and a hash of the requirements, so worktrees share one install
# and a requirements change builds a fresh one instead of altering the old one.
#
# It never touches the NPA config folder, the records file, data drives or any
# other checkout's venv. Do not pip install into the shared environment by hand:
# change the requirements files instead.
#
# Optional overrides: NPA_SETUP_PYTHON (interpreter used to build the venv),
# NPA_VENV_CACHE (cache folder).
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$root"

if [[ -e venv && ! -L venv ]]; then
    echo "This checkout already has its own venv; leaving it unchanged."
else
    python=${NPA_SETUP_PYTHON:-python3}
    version=$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    if [[ $version != 3.13 ]]; then
        echo "Note: NPA pins its dependencies for Python 3.13; found $version." >&2
    fi
    key=$(cat requirements.txt requirements-mcp.txt | { shasum -a 256 2>/dev/null || sha256sum; } | cut -c1-12)
    cache=${NPA_VENV_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/npa3}
    env_dir="$cache/venv-py$version-$key"
    lock="$env_dir.lock"
    mkdir -p "$cache"

    # mkdir is atomic, so only one setup builds a given environment at a time.
    waited=0
    until mkdir "$lock" 2>/dev/null; do
        if (( waited >= 900 )); then
            echo "Timed out waiting for another setup ($lock). Remove that folder if no setup is running." >&2
            exit 1
        fi
        sleep 1
        waited=$((waited + 1))
    done
    trap 'rmdir "$lock" 2>/dev/null || true' EXIT

    # .npa-ready is written last; an environment without it is an interrupted build.
    if [[ ! -f $env_dir/.npa-ready ]]; then
        echo "Building the shared development environment (first time for these requirements)..."
        rm -rf "$env_dir"
        "$python" -m venv "$env_dir"
        "$env_dir/bin/python" -m pip install --quiet --disable-pip-version-check \
            -r requirements.txt -r requirements-mcp.txt
        touch "$env_dir/.npa-ready"
    fi
    rmdir "$lock"
    trap - EXIT
    ln -sfn "$env_dir" venv
fi

venv/bin/python -c 'import PyQt6.QtWidgets, numpy, scipy, pandas, matplotlib, h5py, nptdms, pyabf, pytest'
echo "NPA setup done: $(venv/bin/python -V), venv -> $(readlink venv 2>/dev/null || echo 'local folder')"
