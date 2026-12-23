"""Score CAD work against bench/tasks.json.

  python bench/score.py                      score the models named bench_<task> in the models folder
  python bench/score.py --models DIR         ... in another models folder
  python bench/score.py --solutions [-j 2]   test the benchmark itself: every reference solution must meet all
                                             its rules, and its spoiled version must fail at least one

To run an agent: give it the "ask" of each task, tell it to use only the build123d-cad tools and to name each
model bench_<task>. Do not show it the rules or the solutions.
"""
import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TASKS = json.loads((HERE / "tasks.json").read_text())


def text(result):
    return "\n".join(getattr(c, "text", "") for c in result.content)


async def judge(c, model, task):
    """(rules met, rules in all, failing lines) for one built model."""
    met = of = 0
    failed = []
    for part, rules in (task.get("parts") or {"": task["rules"]}).items():
        name = f"{model}/{part}" if part else model
        r = text(await c.call_tool("check", {"name": name, "rules": rules}))
        lines = [x for x in r.splitlines() if x.startswith(("PASS", "FAIL"))]
        met += sum(x.startswith("PASS") for x in lines)
        of += len(lines) or 1
        failed += [f"{part}: {x[6:]}" if part else x[6:] for x in lines if x.startswith("FAIL")] or ([] if lines else [r.splitlines()[0]])
    return met, of, failed


def client(models):
    env = {"CAD_MODELS_DIR": str(models), "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    return Client(StdioServerParameters(command=sys.executable, args=[str(ROOT / "cadmcp" / "server.py")], env=env))


async def score(models):
    total = done = 0
    async with client(models) as c:
        for t in TASKS:
            total += 1
            model, log = f"bench_{t['id']}", models / f"bench_{t['id']}" / "history.jsonl"
            builds = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
            if not (models / model / "model.step").exists():
                print(f"--    {t['id']:<14} level {t['level']}  not built" + (f" after {len(builds)} tries" if builds else ""))
                continue
            met, of, failed = await judge(c, model, t)
            done += met == of
            print(f"{'PASS' if met == of else 'FAIL'}  {t['id']:<14} level {t['level']}  {met} of {of} rules, {len(builds)} builds, "
                  f"{sum(b['seconds'] for b in builds):.0f} s building")
            for x in failed:
                print(f"        {x}")
    print(f"\n{done} of {total} tasks solved")
    return done == total


async def self_test(jobs):
    """A rule nobody can meet, or one that never fails, makes a benchmark worthless."""
    good, gate = [], asyncio.Semaphore(jobs)

    async def one(t):
        async with gate:
            with tempfile.TemporaryDirectory(prefix="cadbench-") as d:
                async with client(Path(d)) as c:
                    src = str(HERE / "solutions" / f"{t['id']}.py")
                    r = text(await c.call_tool("build", {"name": "good", "path": src}))
                    met, of, failed = await judge(c, "good", t) if "OK 'good'" in r else (0, 1, [r[:300]])
                    s = text(await c.call_tool("build", {"name": "spoiled", "base": "good", "params": t["spoil"]}))
                    m2, o2, why = await judge(c, "spoiled", t) if "OK 'spoiled'" in s else (0, 1, ["did not build: " + s[:200]])
            ok = met == of and m2 < o2 and not why[0].startswith("did not build")
            good.append(ok)
            print(f"{'PASS' if ok else 'FAIL'}  bench {t['id']:<14} solution meets {met} of {of}; with {t['spoil']} it fails: "
                  f"{why[0][:110] if why else 'NOTHING'}", flush=True)
            for x in failed:
                print(f"        solution: {x}", flush=True)
    await asyncio.gather(*(one(t) for t in TASKS))
    print("\nALL PASSED" if all(good) else f"\n{good.count(False)} of {len(good)} tasks are broken")
    return all(good)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--models", type=Path, default=Path(os.environ.get("CAD_MODELS_DIR", ROOT / "cad_models")))
    p.add_argument("--solutions", action="store_true")
    p.add_argument("-j", type=int, default=2)
    a = p.parse_args()
    sys.exit(0 if asyncio.run(self_test(a.j) if a.solutions else score(a.models)) else 1)
