"""The investigation loop: think, call a tool, read the result, repeat, submit a grounded report."""
import asyncio
import json
import time
from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from .. import config as C
from . import tools as T
from .llm import AnthropicBrain, LLMError, OpenAIBrain, Result
from .rules import RulesBrain
from .schema import Report, ground

Emit = Callable[[str, dict], Awaitable[None]]


def make_brain(provider: str, brief: str, alerts: list[dict]):
    if provider == "anthropic":
        return AnthropicBrain(brief, T.specs())
    if provider == "openai":
        return OpenAIBrain(brief, T.specs())
    return RulesBrain(alerts)


def escalation(reason: str) -> dict:
    return {"headline": "NightWatch could not find the cause. A human needs to look.", "root_cause": reason, "category": "unknown",
            "culprit_deploy_id": None, "confidence": 0.0, "evidence": [], "ruled_out": [],
            "action": {"type": "escalate_to_human", "params": {}}, "action_reason": "No conclusion passed the evidence check.", "follow_ups": []}


async def investigate(box: T.Toolbox, alerts: list[dict], emit: Emit, provider: str | None = None) -> dict:
    """Returns {report, engine, usage, seconds}. Never raises: the worst outcome is an escalation."""
    provider = provider or C.LLM_PROVIDER
    brief = "Incident opened at " + T.clock(box.opened_at) + ". Alerts:\n" + "\n".join(f"- {a['message']}" for a in alerts)
    started, usage = time.monotonic(), {"input_tokens": 0, "output_tokens": 0, "tool_calls": 0}
    try:
        brain = make_brain(provider, brief, alerts)
    except LLMError as e:
        await emit("note", {"text": f"{e}. Continuing with the built-in rules engine."})
        brain = RulesBrain(alerts)
    results, nudge, rejected = [], "", 0

    def done(report: dict) -> dict:
        return {"report": report, "engine": brain.name, "usage": usage, "seconds": round(time.monotonic() - started, 1)}

    for step in range(C.MAX_STEPS + 3):
        left = C.INVESTIGATION_TIMEOUT_S - (time.monotonic() - started)
        if left <= 0:
            return done(escalation("The investigation ran out of time."))
        if step >= C.MAX_STEPS:
            nudge = "You are out of tool calls. Call submit_report now with what you know."
        try:
            turn = await asyncio.wait_for(brain.next(results, nudge), left)
        except (LLMError, asyncio.TimeoutError, KeyError, TypeError) as e:
            if isinstance(brain, RulesBrain):
                return done(escalation(f"The rules engine failed: {e}"))
            await emit("note", {"text": f"The model stopped responding ({str(e) or type(e).__name__}). Continuing with the built-in rules engine."})
            brain, results, nudge = RulesBrain(alerts), [], ""
            continue
        nudge = ""
        for k in ("input_tokens", "output_tokens"):
            usage[k] += turn.usage.get(k, 0)
        if turn.text:
            await emit("thought", {"text": turn.text})
        if not turn.calls:
            results, nudge = [], "Keep going: call a tool, or call submit_report if you are done."
            continue
        results = []
        for call in turn.calls:
            if call.name == T.REPORT_TOOL:
                try:
                    report = Report.model_validate(call.args)
                    problems = ground(report, box.transcript)
                except ValidationError as e:
                    problems = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:6]]
                if not problems:
                    return done(report.model_dump())
                rejected += 1
                await emit("rejected", {"problems": problems})
                if rejected >= 3:
                    return done(escalation("The agent's report failed the evidence check three times."))
                results.append(Result(call, "report", json.dumps({"rejected": problems}), True))
                continue
            args = dict(call.args or {})
            thought = args.pop("thought", "")
            if thought and not turn.text:
                await emit("thought", {"text": str(thought)[:600]})
            t = time.monotonic()
            label = f"T{len(box.transcript) + 1}"
            await emit("tool_call", {"id": label, "tool": call.name, "args": args})
            text, failed = await box.run(call.name, args)
            if label not in box.transcript:
                label = "error"
            usage["tool_calls"] += 1
            await emit("tool_result", {"id": label, "tool": call.name, "ok": not failed, "ms": round((time.monotonic() - t) * 1000), "output": text})
            results.append(Result(call, label, text, failed))
    return done(escalation("The agent used every step without reaching a conclusion."))
