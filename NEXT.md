# NEXT

State 2026-12-12: `build123d-cad` MCP server v0.1 registered at user scope (`claude mcp get build123d-cad` → Connected). 15/15 end-to-end checks pass. Repo: private GitHub `ro-rbl/build123d-cad`.

## Outstanding
- [ ] **Confirm the tools load in a fresh Claude Code session.** Registration was checked with `claude mcp get`; no new session has called the tools yet.
      Resume: open a new session anywhere, ask it to `list_models`.
- [ ] **Build a real part with it** and note where the agent still struggles. That decides what v0.2 adds.
- [ ] v0.2 candidates (pick based on the real-part test):
      - countersinks / cones, pockets, threads in feature recognition
      - wall-thickness and overhang (printability) checks
      - intent checks: `check(name, rules)`, e.g. "fits M3", "max size 100 mm"

## Run tests
```bash
cd ~/build123d-cad && with-timeout 300 .venv/bin/python cadmcp/test_client.py
```

## Rebuild the environment
```bash
cd ~/build123d-cad && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```
