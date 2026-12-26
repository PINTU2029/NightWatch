"""Replays the evidence of one real miss from the benchmark through the rules engine."""
import json

from nightwatch.agent.llm import Result
from nightwatch.agent.rules import RulesBrain

ANSWERS = {
    "service_overview": {"most_abnormal_first": [
        {"signal": "db_pool_wait_p95_ms", "route": None, "now": "1.2s", "normal": "1ms", "ratio": 1166},
        {"signal": "latency_p95_ms", "route": "/orders", "now": "1.6s", "normal": "5ms", "ratio": 365},
        {"signal": "event_loop_lag_p95_ms", "route": None, "now": "393ms", "normal": "2ms", "ratio": 204},
        {"signal": "db_query_p95_ms", "route": None, "now": "366ms", "normal": "7ms", "ratio": 49},
        {"signal": "payments_p95_ms", "route": None, "now": "748ms", "normal": "49ms", "ratio": 15}]},
    "recent_deploys": {"deploys": [
        {"deploy_id": "fb792a2", "version": "v2", "author": "Aditi", "message": "Debounce double clicks", "changed_files": ["checkout.py"], "kind": "deploy", "seconds_before_incident": 6}]},
    "inspect_database": {"blocking_sessions": []},
    "query_logs": {"groups": [{"level": "ERROR", "still_happening": True, "count": 1, "fields": {"traceback": ["v2/checkout.py:10 in place_order"]},
                               "sample": "TimeoutError: db pool exhausted: no free connection after 2s (pool size 10)"}]},
    "get_deploy_diff": {"id": "fb792a2", "diff": "--- a/checkout.py\n+++ b/checkout.py\n+    time.sleep(0.12)"},
}


async def test_pool_timeouts_caused_by_a_blocked_loop_do_not_hide_the_cause():
    brain = RulesBrain([{"signal": "latency_p95_ms", "route": "/orders", "message": "/orders is slow", "value": 1600, "baseline": 5}])
    turn, n = await brain.next([]), 0
    while turn.calls[0].name != "submit_report":
        n += 1
        turn = await brain.next([Result(turn.calls[0], f"T{n}", json.dumps(ANSWERS[turn.calls[0].name]))])
    report = turn.calls[0].args
    assert report["category"] == "blocking_code" and report["culprit_deploy_id"] == "fb792a2"
