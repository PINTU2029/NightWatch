"""Scrapes Prometheus metrics and turns raw counters into the signals humans talk about (p95, error rate, ...)."""
import math
import time
from collections import defaultdict, deque

from prometheus_client.parser import text_string_to_metric_families

ROUTES = ("/orders", "/products/{id}", "/search", "/checkout")


def parse(text: str) -> dict[tuple[str, tuple], float]:
    out = {}
    for fam in text_string_to_metric_families(text):
        for s in fam.samples:
            out[(s.name, tuple(sorted(s.labels.items())))] = s.value
    return out


def quantile(q: float, buckets: list[tuple[float, float]]) -> float | None:
    """Same linear interpolation as PromQL's histogram_quantile. `buckets` are cumulative (le, count)."""
    buckets = sorted(buckets)
    total = buckets[-1][1] if buckets else 0
    if total <= 0:
        return None
    rank, lo, seen = q * total, 0.0, 0.0
    for le, count in buckets:
        if count >= rank:
            if math.isinf(le):
                return lo
            return lo + (le - lo) * ((rank - seen) / (count - seen) if count > seen else 0)
        lo, seen = le, count
    return lo


class Derive:
    """Keeps a short window of scrapes and derives signals from the deltas."""

    def __init__(self, window_s: float):
        self.window_s = window_s
        self.scrapes: deque = deque()

    def add(self, raw: dict, now: float | None = None) -> dict[tuple[str, str], float]:
        now = now or time.time()
        if self.scrapes:
            last = self.scrapes[-1][1]
            key = next((k for k in raw if k[0] == "db_query_duration_seconds_count"), None)
            if key and raw[key] < last.get(key, 0):
                self.scrapes.clear()  # the service restarted, so its counters went back to zero
        self.scrapes.append((now, raw))
        while len(self.scrapes) > 2 and now - self.scrapes[1][0] >= self.window_s:
            self.scrapes.popleft()
        t0, old = self.scrapes[0]
        if now - t0 < 1:
            return {}
        dt = now - t0

        def delta(k):
            return raw[k] - old.get(k, 0)

        hist, reqs, pay = defaultdict(list), defaultdict(dict), {}
        for k in raw:
            name, labels = k[0], dict(k[1])
            if name.endswith("_bucket"):
                hist[(name[:-7], labels.get("route", ""))].append((float(labels["le"]), delta(k)))
            elif name == "http_requests_total":
                reqs[labels["route"]][labels["status"]] = delta(k)
            elif name == "payments_requests_total":
                pay[labels["outcome"]] = delta(k)

        out: dict[tuple[str, str], float] = {}

        def q(metric, signal, p, route=""):
            v = quantile(p, hist.get((metric, route), []))
            if v is not None:
                out[(signal, route)] = round(v * 1000, 2)

        for route in ROUTES:
            q("http_request_duration_seconds", "latency_p95_ms", .95, route)
            q("http_request_duration_seconds", "latency_p50_ms", .50, route)
            by = reqs.get(route, {})
            total = sum(v for s, v in by.items() if s != "429")  # throttled requests were not served
            out[("requests_per_s", route)] = round(total / dt, 2)
            if total >= 5:
                out[("error_rate", route)] = round(sum(v for s, v in by.items() if s >= "500") / total, 4)
                out[("rejected_rate", route)] = round(sum(v for s, v in by.items() if "400" <= s < "500" and s != "429") / total, 4)
        out[("requests_per_s", "")] = round(sum(v for b in reqs.values() for s, v in b.items() if s != "429") / dt, 2)
        q("db_query_duration_seconds", "db_query_p95_ms", .95)
        q("db_pool_wait_seconds", "db_pool_wait_p95_ms", .95)
        q("payments_duration_seconds", "payments_p95_ms", .95)
        q("event_loop_lag_seconds", "event_loop_lag_p95_ms", .95)
        n = sum(pay.values())
        if n >= 3:
            out[("payments_error_rate", "")] = round(1 - pay.get("200", 0) / n, 4)
        queries = delta(("db_query_duration_seconds_count", ()))
        served = sum(sum(b.values()) for b in reqs.values())
        if served:
            out[("db_queries_per_request", "")] = round(queries / served, 2)

        def g(name):
            return raw.get((name, ()), 0.0)

        out[("memory_mb", "")] = round(g("memory_rss_bytes") / 1048576, 1)
        out[("disk_used_pct", "")] = round(100 * g("disk_used_bytes") / (g("disk_quota_bytes") or 1), 2)
        out[("cpu_pct", "")] = round(g("cpu_percent"), 1)
        out[("db_pool_in_use", "")] = g("db_pool_in_use")
        return out
