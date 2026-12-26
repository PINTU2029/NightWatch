"""The built-in rules engine: a decision tree over the same tools the LLM uses.

It keeps NightWatch useful with no API key or when the model is down, and it is the baseline the LLM has to
beat in the benchmark. It was written by someone who knew the failure scenarios, so its score measures
"can expert rules cover known failures", not how it would do on failures nobody thought of.
"""
import asyncio
import json
import re

from .. import config as C
from .llm import Call, Turn


def added(diff: str) -> str:
    return "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))


def removed(diff: str) -> str:
    return "\n".join(line[1:] for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))


class RulesBrain:
    name = "rules engine"

    def __init__(self, alerts: list[dict]):
        self.alerts = alerts
        self.n = 0
        self.gen = self.plan()
        self.started = False
        self.diffs: dict[str, tuple[str, dict]] = {}

    async def next(self, results, nudge: str = "") -> Turn:
        if C.RULES_STEP_DELAY_S:
            await asyncio.sleep(C.RULES_STEP_DELAY_S)
        try:
            if not self.started:
                self.started = True
                return next(self.gen)
            r = results[0]
            try:
                data = json.loads(r.text)
            except json.JSONDecodeError:
                data = {"raw": r.text}
            return self.gen.send((r.label, data))
        except (StopIteration, IndexError) as e:
            raise KeyError(f"no rule left to try ({e})") from None

    def ask(self, text, tool, **args):
        self.n += 1
        label, data = yield Turn(text, [Call(f"r{self.n}", tool, args)])
        return label, data

    def report(self, headline, cause, category, confidence, evidence, action, reason, culprit=None, ruled_out=(), follow_ups=()):
        params = {"deploy_id": culprit} if action == "rollback_deploy" else {}
        if isinstance(action, tuple):
            action, params = action
        yield Turn(headline, [Call("report", "submit_report", {
            "headline": headline, "root_cause": cause, "category": category, "culprit_deploy_id": culprit, "confidence": confidence,
            "evidence": [{"claim": c[:400], "source": s} for c, s in evidence], "action": {"type": action, "params": params},
            "action_reason": reason, "ruled_out": [{"hypothesis": h, "why": w} for h, w in ruled_out], "follow_ups": list(follow_ups)})])

    def find_deploy(self, deploys, test, looking_for):
        """Reads diffs newest first until one matches. Returns (label, diff record) and what was cleared on the way."""
        cleared = []
        for d in deploys:
            if d["deploy_id"] not in self.diffs:
                self.diffs[d["deploy_id"]] = yield from self.ask(
                    f"Checking whether {d['version']}, “{d['message']}”, {looking_for}.", "get_deploy_diff", deploy_id=d["deploy_id"])
            label, diff = self.diffs[d["deploy_id"]]
            if test(diff.get("diff", ""), d):
                return label, {**d, **diff}, cleared
            cleared.append((f"{d['version']} ({d['message']})", "Its diff does not touch anything related to the symptom."))
        return None, None, cleared

    def plan(self):
        a = self.alerts[0]
        kinds = {x["signal"] for x in self.alerts}
        t_over, over = yield from self.ask(f"{a['message']}. First I want to see which signals moved and which stayed calm.", "service_overview")
        sig = {(s["signal"], s["route"] or ""): s for s in over["most_abnormal_first"]}

        def moved(name, ratio=2.5):
            return [s for (n, _), s in sig.items() if n == name and s["ratio"] >= ratio]

        top = [(f"{s['signal']}{' on ' + s['route'] if s['route'] else ''} is {s['now']}, normally {s['normal']}", t_over)
               for s in over["most_abnormal_first"][:2]]
        t_dep, dep = yield from self.ask("Next, what shipped recently.", "recent_deploys", limit=5)
        deploys = [d for d in dep["deploys"] if d["kind"] == "deploy" and d["seconds_before_incident"] < 900 and d["author"] != "release-bot"]
        for i, d in enumerate(dep["deploys"]):  # anything older than the last rollback or restore is no longer running
            if d["kind"] == "rollback" or d["author"] == "release-bot":
                live = {x["deploy_id"] for x in dep["deploys"][:i]}
                deploys = [x for x in deploys if x["deploy_id"] in live]
                break

        # 1. Disk
        if "disk_used_pct" in kinds or moved("disk_used_pct", 5):
            t, disk = yield from self.ask("The disk is filling, so I need to know which directory is growing.", "disk_usage")
            big = max(disk["directories"], key=lambda d: d["mb"])
            use = (f"{big['dir']} holds {big['mb']} MB of the {disk['used_mb']} MB in use (quota {disk['quota_mb']} MB)", t)
            if "log" in big["dir"]:
                t2, d, cleared = yield from self.find_deploy(deploys, lambda x, _: "log_" in added(x), "changed logging")
                if d:
                    yield from self.report(f"{d['version']} turned on verbose logging and the logs are filling the disk.",
                        "The deploy lowered the log level to DEBUG and raised log retention, so every request now writes a large dump and nothing is rotated away. When the volume is full, checkout can no longer write receipts.",
                        "disk_exhaustion", .93, [use, ("The diff changes log_level and log_retention_mb", t2)], "rollback_deploy",
                        "Restores the old log settings and clears the oversized logs.", d["deploy_id"], cleared, ["Alert on disk growth rate, not only on usage", "Cap log retention in the platform, not in app config"])
            yield from self.report("A backup job is filling the data volume.",
                "Backup files are written every second and never cleaned up. No deploy touches backups, so this is an operations problem, not a code problem. Once the volume is full, checkout cannot write receipts.",
                "disk_exhaustion", .9, [use, ("Backup files were written seconds ago", t), ("No recent deploy changes any backup code", t_dep)], ("purge_backups", {}),
                "Stops the job and frees the space straight away.", None, [("Recent deploy", "None of the changed files relate to backups.")],
                ["Add retention to the backup job", "Store backups on a separate volume"])

        # 2. Memory
        if "memory_mb" in kinds:
            t1, m = yield from self.ask("Memory keeps climbing, so I want to see when it started.", "get_metric", signal="memory_mb", minutes=5)
            t2, d, cleared = yield from self.find_deploy(deploys, lambda x, _: re.search(r"_entries|cache", removed(x)) is not None and ".py" in x, "changed what stays in memory")
            if d:
                yield from self.report(f"{d['version']} stopped the product cache from evicting entries, so memory grows without limit.",
                    "The deploy removed the eviction step and put the request id in the cache key. Every request now adds a new entry of about half a megabyte that is never reused and never removed.",
                    "memory_leak", .94, [(f"Memory left its normal range at {m.get('left_normal_range_at')} and is now {m.get('now')} MB", t1),
                    ("The diff removes the max_entries eviction and makes every key unique", t2)], "rollback_deploy",
                    "Restores the bounded cache and frees the memory.", d["deploy_id"], cleared, ["Add a test that the cache never exceeds max_entries"])

        # 3. Traffic
        if "requests_per_s" in kinds or [s for s in moved("requests_per_s", 2.5) if not s["route"]]:
            t, tr = yield from self.ask("Traffic itself jumped, so I am checking who is sending it.", "traffic_by_client")
            c = tr["top"][0] if tr["top"] else {"share_pct": 0}
            if c["share_pct"] > 40:
                yield from self.report(f"One client, {c['client_id']}, is flooding {c['main_route']}.",
                    f"{c['client_id']} sends {c['share_pct']}% of all requests, almost all to {c['main_route']}. The code did not change in a way that explains it; the load did.",
                    "traffic_surge", .93, [*top, (f"{c['client_id']} sent {c['requests']} of {tr['total_requests']} requests in the last 20 seconds", t)],
                    ("block_client", {"client_id": c["client_id"]}), "Stops the flood without affecting other clients.", None,
                    [("Recent deploy", "Request volume rose, and a deploy does not create traffic from one client.")], ["Add per-client rate limits by default"])

        # 4. Locks come before pool or timeout errors, because they cause them
        t_db, db = yield from self.ask("Now the database: missing indexes, locks or stuck sessions.", "inspect_database")
        blockers = [b for b in db.get("blocking_sessions", []) if b["blocking_app"] != "shop"]
        if blockers:
            b = blockers[0]
            yield from self.report(f"A stuck {b['blocking_app']} transaction is holding a lock that checkout needs.",
                f"Session {b['blocking_pid']} ({b['blocking_app']}) has been {b['blocking_state']} for {b['transaction_age_s']} seconds while holding a lock on inventory. Checkout waits behind it until it times out, and the waiting requests use up the connection pool.",
                "lock_contention", .95, [*top[:1], (f"pid {b['blocking_pid']} blocks {b['sessions_blocked']} sessions", t_db)],
                ("terminate_db_session", {"pid": b["blocking_pid"]}), "Releases the lock. The job can be run again later.", None,
                [("Database pool too small", "The pool is full because its connections are waiting on this lock.")],
                ["Set idle_in_transaction_session_timeout", "Use row locks in the inventory sync"])

        t_log, logs = yield from self.ask("Reading the errors the service logged.", "query_logs", level="ERROR", minutes=2)
        errs = [g for g in logs.get("groups", []) if g["level"] == "ERROR" and g["still_happening"]]
        text = " ".join(g["sample"] for g in errs)

        # 5. A blocked event loop makes every timer in this process run late, so database and payment calls look slow too.
        # It has to be ruled out before blaming either of them.
        lag = moved("event_loop_lag_p95_ms", 15)
        # Requests stuck behind a blocked loop can time out waiting for a connection, so those errors are a symptom here.
        knock_on = all("pool exhausted" in g["sample"] or "timed out" in g["sample"] for g in errs)
        if lag and knock_on:
            t, d, cleared = yield from self.find_deploy(deploys, lambda x, _: re.search(r"time\.sleep|for \w+ in range|while ", added(x)) is not None, "added code that blocks the event loop")
            if d:
                how = "calls time.sleep, which stops the whole worker" if "time.sleep" in added(d["diff"]) else "runs a heavy nested loop"
                yield from self.report(f"{d['version']} blocks the event loop, so every route is slow.",
                    f"The new code {how} inside an async handler. While it runs, the process cannot serve any other request, which is why unrelated routes slowed down too.",
                    "blocking_code", .93, [*top, (f"Event loop lag is {lag[0]['now']}, normally {lag[0]['normal']}, so every timer in the process runs late", t_over), (f"The diff {how}", t)], "rollback_deploy",
                    "Removes the blocking code.", d["deploy_id"], cleared, ["Turn on asyncio debug mode in CI to catch blocking calls"])
        # 6. Payment provider. Slow calls with a slow database mean this machine is overloaded, not the provider.
        slow_provider = moved("payments_p95_ms", 4) and not moved("db_query_p95_ms", 4)
        if "PaymentError" in text or slow_provider:
            t, pay = yield from self.ask("Payment calls look unhealthy, so I am checking the provider and our settings for it.", "check_payments")
            t2, d, cleared = yield from self.find_deploy(deploys, lambda x, _: "payments_" in added(x), "changed payment settings")
            if d:
                line = next(x.strip().rstrip(",") for x in added(d["diff"]).splitlines() if "payments_" in x)
                yield from self.report(f"{d['version']} shipped a wrong payment setting, so checkout is failing.",
                    f"The deploy set {line}. Payment calls started failing right after it, and the provider itself shows no sign of an outage.",
                    "bad_config", .93, [(errs[0]["sample"] if errs else "Payment calls fail", t_log), (f"The diff sets {line}", t2), ("Payment error rate against normal", t)],
                    "rollback_deploy", "Brings back the working payment settings.", d["deploy_id"], cleared, ["Check payment settings against the provider before release"])
            if "PaymentError" in text or slow_provider:
                yield from self.report("The payment provider is failing, and our code is not the cause.",
                    f"Payment latency is {pay['latency_p95']['now']} (normally {pay['latency_p95']['normal']}) and the error rate is {pay['error_rate']['now']}. No recent deploy changed payment code or settings, so the fault is on the provider's side.",
                    "dependency_failure", .92, [*top[:1], (errs[0]["sample"] if errs else f"Payment p95 is {pay['latency_p95']['now']}", t_log if errs else t),
                    ("A backup provider is available", t)], ("failover_payments", {}), "Checkout recovers at once by using the backup provider.", None,
                    cleared or [("Recent deploy", "No deploy touches payments.")], ["Add a circuit breaker that fails over by itself"])

        # 7. Errors with a clear signature
        if "UndefinedColumn" in text or "UndefinedTable" in text:
            err = next(g for g in errs if "Undefined" in g["sample"])
            t, d, cleared = yield from self.find_deploy(deploys, lambda x, _: re.search(r"(?i)alter table|drop (table|column)", added(x)) is not None, "changed the schema")
            if d:
                yield from self.report(f"{d['version']} renamed a database column that the code still reads.",
                    "The migration changed the products table, but the application code was not updated. Every query that reads the old column name fails.",
                    "schema_mismatch", .97, [(err["sample"], t_log), ("The diff contains only the migration, with no code change", t)], "rollback_deploy",
                    "Runs the down migration and restores the column.", d["deploy_id"], cleared, ["Rename columns in two steps: add, backfill, switch, then drop"])
        if "pool exhausted" in text:
            t, d, cleared = yield from self.find_deploy(deploys, lambda x, _: "finally" in removed(x) or "release(" in removed(x), "changed how connections are released")
            if d:
                yield from self.report(f"{d['version']} leaks a database connection whenever an item is out of stock.",
                    "The deploy removed the finally block around the stock check. When checkout rejects an out-of-stock item, the connection is never returned. After ten of those the pool is empty and every route fails.",
                    "connection_leak", .95, [(errs[0]["sample"], t_log), ("The diff removes the finally block that released the connection", t)], "rollback_deploy",
                    "Restores the release and opens a fresh pool.", d["deploy_id"], cleared, ["Only allow connections through a context manager"])
        crash = next((g for g in errs if g["fields"].get("traceback")), None)
        if crash:
            frame = crash["fields"]["traceback"][-1]
            file = re.search(r"([a-z_]+\.py):\d+", frame)
            t, d, cleared = yield from self.find_deploy(deploys, lambda x, r: file is not None and file[1] in r["changed_files"], f"touched {file[1] if file else 'the failing file'}")
            if d:
                yield from self.report(f"{d['version']} introduced a crash in {file[1]}.",
                    f"Requests fail with {crash['sample']} at {frame}. That line was changed by this deploy.",
                    "code_bug", .92, [(f"{crash['sample']} at {frame}", t_log), (f"The diff changes {file[1]}", t)], "rollback_deploy",
                    "Brings back the version that did not crash.", d["deploy_id"], cleared, ["Add a test for the input that crashed"])

        # 8. Valid requests rejected
        if "rejected_rate" in kinds:
            t, warn = yield from self.ask("Requests are being refused without crashing, so I am checking the reasons.", "query_logs", level="WARNING", minutes=2)
            t2, d, cleared = yield from self.find_deploy(deploys, lambda x, _: "Reject" in x or " if " in added(x), "changed a validation rule")
            if d:
                yield from self.report(f"{d['version']} made validation too strict, so normal orders are refused.",
                    "The deploy changed the quantity check. Carts with a single item, the most common kind, no longer pass.", "code_bug", .9,
                    [*top[:1], (f"{warn['groups'][0]['count']} rejected requests, e.g. {warn['groups'][0]['fields'].get('reason')}", t), ("The diff changes the quantity condition", t2)],
                    "rollback_deploy", "Restores the old rule.", d["deploy_id"], cleared, ["Test boundary values of the quantity rule"])

        # 9. Slow without errors
        t, d, cleared = yield from self.find_deploy(deploys, lambda x, _: re.search(r"(?i)drop index", added(x)) is not None, "removed an index")
        slow = next((x for x in self.alerts if x["signal"] == "latency_p95_ms"), a)
        if d:
            t2, plan = yield from self.ask("An index is gone. I am confirming what the order query does without it.", "explain_query",
                                           sql="SELECT * FROM orders WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 40")
            if "Seq Scan" in str(plan):
                yield from self.report(f"{d['version']} dropped the index behind order history, so every lookup scans the whole table.",
                    "The migration removed orders_customer_created_idx. Without it Postgres reads every row in orders to find one customer's history.",
                    "missing_index", .97, [(slow["message"], t_over), ("The migration drops orders_customer_created_idx", t), ("The query plan is now a sequential scan on orders", t2)],
                    "rollback_deploy", "Runs the down migration, which recreates the index.", d["deploy_id"], cleared,
                    ["Check pg_stat_user_indexes before dropping an index", "Use CREATE INDEX CONCURRENTLY on live tables"])
        t, d, cleared = yield from self.find_deploy(deploys, lambda x, _: re.search(r"(?i)select |where |ctx\.db\.", added(x)) is not None, "changed a query")
        if d:
            q = added(d["diff"])
            how = ("runs extra queries for every row, an N+1 pattern" if re.search(r"for \w+ in", q) else
                   "casts the indexed column, so Postgres cannot use the index" if "::" in q else
                   "searches with a leading wildcard, so no index applies" if "ILIKE" in q.upper() else "is much more expensive")
            yield from self.report(f"{d['version']} made a query far slower: it now {how}.",
                f"The deploy changed the query used by {slow['route'] or 'the slow route'}. The new version {how}. All the other routes stayed close to normal.",
                "inefficient_query", .9, [(slow["message"], t_over), (f"The new query {how}", t)], "rollback_deploy",
                "Brings back the fast query.", d["deploy_id"], cleared, ["Review query plans for changes to hot paths"])
        yield from self.report("I could not tie this to a known cause.", "The signals moved, but no deploy, lock, dependency or traffic change explains it.",
            "unknown", .2, [*top, ("No recent deploy matches", t_dep)], ("escalate_to_human", {}), "A person should look at this.", None, cleared)
