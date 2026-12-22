#!/usr/bin/env bash
# Install Asset Studio without a container (Linux, x86-64), into native/. Options: ./install.sh --help
set -euo pipefail
cd "$(dirname "$0")"
VERSION=0.14.0 SHA=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9
[ "$(uname -s)-$(uname -m)" = Linux-x86_64 ] || { echo "This installer is for Linux on x86-64. On Windows, use install.bat."; exit 1; }
if [ ! -x native/bin/uv ]; then
  echo "== uv $VERSION (it brings its own Python)"; mkdir -p native/bin
  URL=https://github.com/astral-sh/uv/releases/download/$VERSION/uv-x86_64-unknown-linux-gnu.tar.gz
  if command -v curl >/dev/null; then curl -fsSL "$URL" -o native/bin/uv.tar.gz; else wget -qO native/bin/uv.tar.gz "$URL"; fi
  echo "$SHA  native/bin/uv.tar.gz" | sha256sum -c --quiet || { rm native/bin/uv.tar.gz; echo "The download of uv is damaged: try again."; exit 1; }
  tar xzf native/bin/uv.tar.gz -C native/bin --strip-components=1; rm native/bin/uv.tar.gz
fi
export UV_CACHE_DIR=$PWD/native/cache UV_PYTHON_INSTALL_DIR=$PWD/native/python UV_PYTHON_PREFERENCE=only-managed
exec native/bin/uv run --no-project --python 3.12 scripts/native.py install "$@"
