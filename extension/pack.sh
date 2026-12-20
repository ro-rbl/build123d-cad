#!/bin/sh
# Build build123d-cad.mcpb from the current sources. Run from the repo root.
set -e
cd "$(dirname "$0")"
rm -f server/*.py && mkdir -p server
cp ../cadmcp/server.py ../cadmcp/worker.py ../cadmcp/perceive.py ../cadmcp/importers.py ../cadmcp/annotate.py ../cadmcp/animate.py server/
cp ../requirements.txt requirements.txt
npx -y @anthropic-ai/mcpb@latest validate manifest.json
npx -y @anthropic-ai/mcpb@latest pack . ../build123d-cad.mcpb
