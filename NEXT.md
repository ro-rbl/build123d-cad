# NEXT

v0.6: 15 tools, 282 checks. What each version added is in the git log; what real parts taught us is in [FRICTION.md](FRICTION.md).

## Open
- [ ] **Move to build123d 0.15.** It replaced the CAD binding `OCP` with `nanocct`. Four modules here import `OCP` directly (`motion`, `walls`, `features`, `importers`), so 0.15 does not run yet and `requirements.txt` stays at 0.14.0. `bd_warehouse` 0.4.0 does not accept build123d 0.14 or newer either.
      Resume: install the new versions in a separate environment, port the 23 import lines, then run every check and `bench/score.py --solutions` there.
- [ ] **Give the benchmark to an agent.** So far only its own reference solutions were scored (12 of 12). Then grow it from 12 to 20-30 tasks, with parts an agent gets wrong.
      Resume: an agent builds the `ask` texts of `bench/tasks.json` as `bench_<task>`, then `.venv/bin/python bench/score.py`.
- [ ] **Speed.** Every call loads the CAD library first (about 2 s). A worker that is started ahead and waits for the next call would remove most of it.
- [ ] **Gaps in the report.** A pocket that stays inside the part, slots as features (they show as openings only), threads (their crests show as thin walls).
- [ ] **Try `import_model` on a real downloaded board STEP.** So far it was tested with files this server wrote and with damaged ones.
- [ ] **Raspberry Pi 4 case: assumptions that are not on drawing RP-008343-DS-1.** PCB thickness 1.5 mm (it sets the real gap between lid and base), microSD center y = 28 mm, the sizes of the cutouts, and the connector overhang.
      Resume: measure a real board, or test-print `models/pi4_base.py`.
- [ ] **Other systems.** Everything was tested on macOS with Apple silicon only.
- [ ] **Standards.** Notes follow the usual forms of ASME Y14.5 (`4X Ø2.9 THRU`), and free text follows ASD-STE100 (Simplified Technical English). Neither was compared with the text of the standards.

## Run the tests
```bash
.venv/bin/python cadmcp/test_client.py            # all, two groups at a time
.venv/bin/python cadmcp/test_client.py fit walls  # some groups
.venv/bin/python bench/score.py --solutions       # the benchmark against its own solutions
```
