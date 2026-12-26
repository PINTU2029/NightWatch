"""Builds the postmortem from recorded facts only, so it can never say something that did not happen."""
from .agent.tools import clock


def seconds(a, b) -> str:
    return "n/a" if not a or not b else f"{(b - a).total_seconds():.0f}s"


def render(inc: dict, steps: list[dict]) -> str:
    r = inc["report"] or {}
    out = [f"# Incident {inc['id']}: {inc['title']}", "",
           f"**Severity:** {inc['severity']}  ", f"**Opened:** {inc['opened_at']:%Y-%m-%d} {clock(inc['opened_at'])}  ",
           f"**Time to diagnose:** {seconds(inc['opened_at'], inc['diagnosed_at'])}  ",
           f"**Time to resolve:** {seconds(inc['opened_at'], inc['resolved_at'])}  ", f"**Investigated by:** {inc['engine'] or 'nobody'}", ""]
    if r:
        out += ["## What happened", "", r["headline"], "", r["root_cause"], "", "## Evidence", ""]
        out += [f"- {e['claim']} ({e['source']})" for e in r["evidence"]]
        if r["ruled_out"]:
            out += ["", "## Ruled out", ""] + [f"- **{x['hypothesis']}:** {x['why']}" for x in r["ruled_out"]]
        out += ["", "## Resolution", "", f"{inc['action_result'] or 'No action was taken'}." +
                (f" Approved by {inc['approved_by']}." if inc["approved_by"] else "")]
    out += ["", "## Timeline", "", f"- {clock(inc['opened_at'])} Alert: {inc['alerts'][0]['message']}"]
    for s in steps:
        if s["kind"] in ("thought", "action", "recovered", "note"):
            out.append(f"- {clock(s['ts'])} {s['payload']['text']}")
    if r.get("follow_ups"):
        out += ["", "## Follow-ups", ""] + [f"- [ ] {f}" for f in r["follow_ups"]]
    return "\n".join(out) + "\n"
