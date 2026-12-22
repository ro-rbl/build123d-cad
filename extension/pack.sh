#!/bin/sh
# Build build123d-cad.mcpb from the current sources. Run from the repo root.
set -e
cd "$(dirname "$0")"
rm -f server/*.py && mkdir -p server
for f in ../cadmcp/*.py; do  # everything the server needs, so a new module cannot be forgotten
  case "$f" in */test_*.py) ;; *) cp "$f" server/ ;; esac
done
cp ../requirements.txt requirements.txt
npx -y @anthropic-ai/mcpb@latest validate manifest.json
npx -y @anthropic-ai/mcpb@latest pack . ../build123d-cad.mcpb
