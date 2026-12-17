#!/usr/bin/env bash
# Install an `xpslab` command: a symlink to xpslab.py in this checkout (default: ~/.local/bin).
# The symlink is resolved at run time, so the app keeps using this folder's web/, data/ and backend/.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="${1:-$HOME/.local/bin}"

mkdir -p "$dest"
chmod +x "$repo/xpslab.py"
ln -sfn "$repo/xpslab.py" "$dest/xpslab"
echo "Installed: $dest/xpslab -> $repo/xpslab.py"

case ":$PATH:" in
  *":$dest:"*) ;;
  *) echo "Note: $dest is not on your PATH; add it to your shell profile to run 'xpslab' from anywhere." ;;
esac
