"""Injects each failure into the live system and scores the diagnosis against ground truth.

    python bench/run.py                 # all 20 scenarios
    python bench/run.py db_index lock   # only these

A diagnosis is correct only if ALL of these match: the root-cause category, the exact culprit deploy
(or "no deploy" when none is at fault), and the recommended action. A lucky guess on one is not enough.
"""
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

NW = os.getenv("NIGHTWATCH_URL", "http://localhost:8000")
SHOP = os.getenv("SHOP_URL", "http://localhost:8001")
OPS = {"x-ops-token": os.getenv("OPS_TOKEN", "dev-ops-token")}
APPROVER = {"x-approver-token": os.getenv("NW_APPROVER_TOKEN", "")}
http = httpx.Client(timeout=90)


def wait(check, timeout, every=0.5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = check()
        if v:
            return v
        time.sleep(every)
    return None


def state():
    return http.get(f"{NW}/api/state").json()


def calm():
    http.post(f"{SHOP}/_ops/reset", headers=OPS).raise_for_status()
    seen = {"n": 0, "ts": 0}

    def check():
        s = state()
        t = s["tick"]
        if t.get("ts") != seen["ts"]:
            seen["ts"] = t.get("ts")
            seen["n"] = seen["n"] + 1 if t.get("healthy") and t.get("ready") and not s["incident"] else 0
        return seen["n"] >= 7
    if not wait(check, 150):
        raise SystemExit("The shop did not become healthy. Is everything running?")


def when(s):
    return datetime.fromisoformat(s)


def run(f, engine) -> dict:
    calm()
    newest = (http.get(f"{NW}/api/incidents?limit=1").json() or [{"id": 0}])[0]["id"]
    t0 = datetime.now(timezone.utc)
    r = http.post(f"{SHOP}/_ops/faults/{f['key']}", headers=OPS)
    r.raise_for_status()
    culprit = r.json()["culprit_deploy_id"]
    out = {"key": f["key"], "title": f["title"], "expected": {"category": f["categories"][0], "action": f["actions"][0], "deploy": bool(culprit)}}

    def newest_incident():
        i = http.get(f"{NW}/api/incidents?limit=1").json()
        return i[0] if i and i[0]["id"] > newest else None
    inc = wait(newest_incident, 90)
    if not inc:
        return {**out, "correct": False, "miss": "not detected"}
    out["detect_s"] = round((when(inc["opened_at"]) - t0).total_seconds(), 1)

    def diagnosed():
        i = http.get(f"{NW}/api/incidents/{inc['id']}").json()["incident"]
        return i if i["report"] else None
    inc = wait(diagnosed, 220)
    if not inc:
        return {**out, "correct": False, "miss": "no diagnosis"}
    rep = inc["report"]
    checks = {"category": rep["category"] in f["categories"], "deploy": rep["culprit_deploy_id"] == culprit, "action": rep["action"]["type"] in f["actions"]}
    answered = inc["engine"] == engine  # when the model fails, the rules engine takes over, and its answers must not count for the model
    out |= {"incident_id": inc["id"], "engine": inc["engine"], "checks": checks, "correct": answered and all(checks.values()),
            "diagnose_s": round((when(inc["diagnosed_at"]) - when(inc["opened_at"])).total_seconds(), 1), "tool_calls": inc["usage"]["tool_calls"],
            "tokens": inc["usage"]["input_tokens"] + inc["usage"]["output_tokens"], "confidence": rep["confidence"],
            "said": {"category": rep["category"], "action": rep["action"]["type"], "headline": rep["headline"]}}
    if not answered:
        out["miss"] = f"{engine} did not answer, {inc['engine']} took over"
    if out["correct"]:  # only a right answer gets approved, and then the fix has to work too
        http.post(f"{NW}/api/incidents/{inc['id']}/approve", json={"who": "benchmark"}, headers=APPROVER).raise_for_status()
        done = wait(lambda: (i := http.get(f"{NW}/api/incidents/{inc['id']}").json()["incident"])["status"] in ("resolved", "needs_human") and i, 120)
        out["recovered"] = bool(done and done["status"] == "resolved")
        if out["recovered"]:
            out["resolve_s"] = round((when(done["resolved_at"]) - when(done["opened_at"])).total_seconds(), 1)
    return out


def main():
    faults = http.get(f"{SHOP}/_ops/faults", headers=OPS).json()
    pick = sys.argv[1:]
    faults = [f for f in faults if not pick or f["key"] in pick]
    http.post(f"{NW}/_ops/learning/false", headers=OPS).raise_for_status()
    engine = state()["engine"]
    print(f"Testing: {engine}")
    rows = []
    try:
        for i, f in enumerate(faults, 1):
            r = run(f, engine)
            rows.append(r)
            print(f"[{i:>2}/{len(faults)}] {'PASS' if r['correct'] else 'MISS'} {f['key']:<17} detect {r.get('detect_s', '-')}s  diagnose {r.get('diagnose_s', '-')}s  "
                  f"recovered {r.get('recovered', '-')}  {r.get('miss') or ('' if r['correct'] else r['said'])}", flush=True)
    finally:
        http.post(f"{NW}/_ops/learning/true", headers=OPS)
        http.post(f"{SHOP}/_ops/reset", headers=OPS)
    good = [r for r in rows if r["correct"]]
    med = lambda k: round(statistics.median([r[k] for r in rows if k in r] or [0]), 1)
    summary = {"engine": engine, "ran_at": datetime.now(timezone.utc).isoformat(), "total": len(rows), "correct": len(good),
               "recovered": sum(bool(r.get("recovered")) for r in rows), "median_detect_s": med("detect_s"), "median_diagnose_s": med("diagnose_s"),
               "median_resolve_s": med("resolve_s"), "tokens": sum(r.get("tokens", 0) for r in rows), "scenarios": rows}
    print(f"\n{engine}: {len(good)}/{len(rows)} correct, {summary['recovered']} recovered, median diagnosis {summary['median_diagnose_s']}s")
    if not pick:
        out = Path(__file__).parent / "results"
        out.mkdir(exist_ok=True)
        (out / (engine.replace("/", "-").replace(" ", "-").replace(":", "-") + ".json")).write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
