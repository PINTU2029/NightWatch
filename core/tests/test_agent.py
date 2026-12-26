"""The agent loop against scripted model servers, so both wire formats are tested without a key."""
import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from nightwatch import config as C
from nightwatch.agent import llm, tools
from nightwatch.agent.loop import investigate
from nightwatch.agent.schema import Action, Evidence, Report, RuledOut, ground, tool_schema

ALERTS = [{"message": "/orders p95 latency is 300ms, 75x its normal 4ms", "signal": "latency_p95_ms", "route": "/orders", "value": 300, "baseline": 4, "severity": "warning"}]


def report(**over):
    return {"headline": "v2 dropped an index", "root_cause": "Sequential scans.", "category": "missing_index", "culprit_deploy_id": "abc1234", "confidence": .9,
            "evidence": [{"claim": "latency up", "source": "T1"}, {"claim": "index dropped", "source": "T2"}],
            "action": {"type": "rollback_deploy", "params": {"deploy_id": "abc1234"}}, "action_reason": "restores it", **over}


class FakeBox(tools.Toolbox):
    async def run(self, name, args):
        text = json.dumps({"tool": name, "deploy_id": "abc1234"})
        self.transcript[f"T{len(self.transcript) + 1}"] = text
        return text, False


def box():
    return FakeBox(None, datetime.now(timezone.utc), {}, {})


@pytest.fixture
def server(monkeypatch):
    """Serves queued (status, body) replies and records what the agent sent."""
    state = {"replies": [], "got": []}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            state["got"].append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["content-length"])))))
            status, body = state["replies"].pop(0) if state["replies"] else (400, {"error": "empty script"})
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(C, "ANTHROPIC_BASE_URL", url)
    monkeypatch.setattr(C, "OPENAI_BASE_URL", url)
    monkeypatch.setattr(C, "LLM_MODEL", "test-model")

    async def no_wait(_):
        pass
    monkeypatch.setattr(llm.asyncio, "sleep", no_wait)
    yield state
    s.shutdown()


def claude(*blocks):
    return 200, {"content": list(blocks), "usage": {"input_tokens": 10, "output_tokens": 5}}


def use(i, name, args):
    return {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": args}


async def run(provider):
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))
    return await investigate(box(), ALERTS, emit, provider), events


async def test_anthropic_loop(server):
    thinking = {"type": "thinking", "thinking": "hm", "signature": "sig"}
    server["replies"] = [
        claude(thinking, {"type": "text", "text": "Checking signals."}, use(1, "service_overview", {}), use(2, "recent_deploys", {})),
        claude(use(3, "submit_report", report()))]
    out, events = await run("anthropic")
    assert out["report"]["category"] == "missing_index" and out["engine"] == "test-model"
    assert out["usage"] == {"input_tokens": 20, "output_tokens": 10, "tool_calls": 2}
    second = server["got"][1][1]["messages"]
    assert second[1]["content"][0] == thinking                       # thinking blocks go back untouched
    assert [b["tool_use_id"] for b in second[2]["content"]] == ["toolu_1", "toolu_2"]
    assert second[2]["content"][1]["content"].startswith("[T2]")
    assert events[0] == ("thought", {"text": "Checking signals."})


async def test_openai_loop(server):
    def msg(*calls):
        return 200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]}}]}
    server["replies"] = [msg(("service_overview", {}), ("recent_deploys", {})), msg(("submit_report", report()))]
    out, _ = await run("openai")
    assert out["report"]["culprit_deploy_id"] == "abc1234"
    assert [m["role"] for m in server["got"][1][1]["messages"]] == ["system", "user", "assistant", "tool", "tool"]


async def test_ungrounded_report_is_sent_back(server):
    bad = report(evidence=[{"claim": "x", "source": "T9"}, {"claim": "y", "source": "T1"}])
    server["replies"] = [claude(use(1, "service_overview", {}), use(2, "recent_deploys", {})), claude(use(3, "submit_report", bad)), claude(use(4, "submit_report", report()))]
    out, events = await run("anthropic")
    assert out["report"]["confidence"] == .9
    assert "T9" in next(p for k, p in events if k == "rejected")["problems"][0]


async def test_three_bad_reports_escalate(server):
    server["replies"] = [claude(use(i, "submit_report", {"headline": "trust me"})) for i in range(3)]
    out, _ = await run("anthropic")
    assert out["report"]["action"]["type"] == "escalate_to_human"


async def test_model_outage_falls_back_to_rules(server):
    server["replies"] = [(529, {"error": "overloaded"})] * 4
    out, events = await run("anthropic")
    assert out["engine"] == "rules engine"
    assert any(k == "note" and "rules engine" in p["text"] for k, p in events)


async def test_rate_limit_is_retried(server):
    server["replies"] = [(429, {}), claude(use(1, "service_overview", {}), use(2, "recent_deploys", {})), claude(use(3, "submit_report", report()))]
    assert (await run("anthropic"))[0]["engine"] == "test-model"


def test_rollback_target_must_have_been_seen():
    r = Report.model_validate(report(culprit_deploy_id="fffffff", action={"type": "rollback_deploy", "params": {"deploy_id": "fffffff"}}))
    assert ground(r, {"T1": "abc1234", "T2": ""})


def test_action_outside_the_allowlist_is_invalid():
    with pytest.raises(ValueError):
        Report.model_validate(report(action={"type": "run_shell", "params": {"cmd": "rm -rf /"}}))


def test_secrets_are_redacted():
    assert "hunter2" not in tools.redact('password=hunter2 {"api_key": "hunter2"} token: hunter2')


async def test_only_listed_tools_run():
    b = tools.Toolbox(None, datetime.now(timezone.utc), {}, {})
    assert (await b.run("_ro", {}))[1] and (await b.run("drop_table", {}))[1]


@pytest.mark.parametrize("sql", ["DELETE FROM orders", "SELECT 1; DROP TABLE orders", "UPDATE orders SET qty=1"])
async def test_explain_only_takes_one_select(sql):
    text, failed = await tools.Toolbox(None, datetime.now(timezone.utc), {}, {}).run("explain_query", {"sql": sql})
    assert failed and "only a single SELECT" in text


def test_tool_schema_is_plain_and_matches_the_report_model():
    schema = tool_schema()
    text = json.dumps([t["input_schema"] for t in tools.specs()])
    assert not any(k in text for k in ("$ref", "$defs", "anyOf", "additionalProperties", '"default"'))
    p = schema["properties"]
    assert set(p) == set(Report.model_fields)
    assert set(schema["required"]) == {n for n, f in Report.model_fields.items() if f.is_required()}
    assert set(p["action"]["properties"]) == set(Action.model_fields)
    assert set(p["evidence"]["items"]["properties"]) == set(Evidence.model_fields)
    assert set(p["ruled_out"]["items"]["properties"]) == set(RuledOut.model_fields)


def gemini(*calls):
    return 200, {"choices": [{"message": {"role": "assistant", "tool_calls": [
        {"id": f"c{i}", "type": "function", "extra_content": {"google": {"thought_signature": f"sig{i}"}},
         "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]}}]}


async def test_gemini_thought_signature_goes_back_untouched(server):
    server["replies"] = [gemini(("service_overview", {}), ("recent_deploys", {})), gemini(("submit_report", report()))]
    out, _ = await run("openai")
    assert out["engine"] == "test-model"
    sent = server["got"][1][1]["messages"]
    assert [c["extra_content"]["google"]["thought_signature"] for c in sent[2]["tool_calls"]] == ["sig0", "sig1"]
    assert sent[3]["name"] == "service_overview"


async def test_rate_limit_waits_as_long_as_the_provider_asks(server, monkeypatch):
    waits = []

    async def sleep(s):
        waits.append(s)
    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    limited = 429, [{"error": {"code": 429, "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "23s"}]}}]
    server["replies"] = [limited, gemini(("service_overview", {}), ("recent_deploys", {})), gemini(("submit_report", report()))]
    assert (await run("openai"))[0]["engine"] == "test-model"
    assert 24 in waits


async def test_daily_quota_hands_over_at_once(server):
    server["replies"] = [(429, [{"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}])]
    out, events = await run("openai")
    assert out["engine"] == "rules engine" and len(server["got"]) == 1
    assert any("daily free quota" in p.get("text", "") for _, p in events)


async def test_thought_argument_is_shown_and_not_passed_to_the_tool(server):
    server["replies"] = [gemini(("service_overview", {"thought": "Latency first."}), ("recent_deploys", {"thought": "Then deploys.", "limit": 3})),
                         gemini(("submit_report", report()))]
    _, events = await run("openai")
    assert [p["text"] for k, p in events if k == "thought"] == ["Latency first.", "Then deploys."]
    assert [p["args"] for k, p in events if k == "tool_call"] == [{}, {"limit": 3}]


async def test_explain_accepts_the_parameters_used_in_our_own_code():
    b = tools.Toolbox(None, datetime.now(timezone.utc), {}, {})
    text, failed = await b.run("explain_query", {"sql": "SELECT id FROM orders WHERE customer_id = $1 ORDER BY created_at DESC LIMIT $2"})
    if "Error" in text and any(x in text for x in ("ConnectionRefused", "InvalidCatalog", "InvalidPassword", "UndefinedTable")):
        pytest.skip("the shop database is not seeded")
    assert not failed and "Scan" in text and "One-Time Filter" not in text
