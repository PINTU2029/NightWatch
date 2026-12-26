"""Anomaly detection with robust statistics.

Each signal keeps a baseline of recent HEALTHY values. Median and MAD are used instead of mean and
standard deviation because one spike cannot drag them. An alert needs three things at once: far from
baseline in MADs, a large enough ratio, and an absolute value a human would care about, for several
samples in a row.
"""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from statistics import median


@dataclass
class Alert:
    signal: str
    route: str
    value: float
    baseline: float
    message: str
    severity: str

    def dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Rule:
    min_value: float           # absolute floor
    min_ratio: float = 0       # value / baseline
    min_delta: float = 0       # value - baseline
    ticks: int = 3
    severity: str = "warning"


RULES = {
    "latency_p95_ms": Rule(min_value=25, min_ratio=4, min_delta=20),
    "error_rate": Rule(min_value=.05, min_delta=.05, severity="critical"),
    "rejected_rate": Rule(min_value=.3, min_delta=.25),
    "requests_per_s": Rule(min_value=40, min_ratio=2.5),
    "memory_mb": Rule(min_value=140, min_ratio=1.35, ticks=4),
    "disk_used_pct": Rule(min_value=30, min_delta=20, ticks=3),
}


def robust(values) -> tuple[float, float]:
    m = median(values)
    return m, 1.4826 * median(abs(v - m) for v in values)


def fmt(signal: str, v: float) -> str:
    if signal.endswith("_ms"):
        return f"{v / 1000:.1f}s" if v >= 1000 else f"{v:.0f}ms"
    if signal.endswith("_rate"):
        return f"{v * 100:.0f}%"
    if signal == "disk_used_pct":
        return f"{v:.0f}%"
    if signal == "memory_mb":
        return f"{v:.0f} MB"
    return f"{v:.0f}/s" if signal == "requests_per_s" else f"{v:.1f}"


def describe(signal: str, route: str, v: float, base: float) -> str:
    where = f"{route} " if route else ""
    if signal == "latency_p95_ms":
        return f"{where}p95 latency is {fmt(signal, v)}, {v / max(base, .1):.0f}x its normal {fmt(signal, base)}"
    label = {"error_rate": "error rate", "rejected_rate": "rejected requests", "requests_per_s": "traffic",
             "memory_mb": "Memory", "disk_used_pct": "Disk"}.get(signal, signal)
    text = f"{where}{label} is {fmt(signal, v)}, normally {fmt(signal, base)}"
    return text[0].upper() + text[1:] if not where else text


class Detector:
    MIN_SAMPLES = 8
    WARMUP = 10          # the first scrapes after a start measure cold caches, not normal behaviour

    def __init__(self, history: int = 150):
        self.base: dict = defaultdict(lambda: deque(maxlen=history))
        self.streak: dict = defaultdict(int)
        self.recent: dict = defaultdict(lambda: deque(maxlen=6))
        self.skip = self.WARMUP

    def baseline(self, key) -> float | None:
        b = self.base.get(key)
        return median(b) if b and len(b) >= self.MIN_SAMPLES else None

    def breaches(self, key, v: float) -> bool:
        rule, b = RULES.get(key[0]), self.base[key]
        if not rule or len(b) < self.MIN_SAMPLES or (key[0] == "requests_per_s" and key[1]):
            return False
        m, mad = robust(b)
        if v < rule.min_value or v < m * rule.min_ratio or v < m + rule.min_delta or v < m + 5 * mad:
            return False
        if key[0] == "memory_mb":  # high but flat is a bigger cache, high and climbing is a leak
            r = self.recent[key]
            return len(r) >= 4 and r[-1] > r[0]
        return True

    def step(self, sample: dict, learn: bool = True) -> list[Alert]:
        """Feed one scrape. `learn=False` while an incident is open, so failure never becomes the baseline."""
        alerts = []
        if self.skip:
            self.skip -= 1
            return alerts
        for key, v in sample.items():
            self.recent[key].append(v)
            if self.breaches(key, v):
                self.streak[key] += 1
                rule = RULES[key[0]]
                if self.streak[key] >= rule.ticks:
                    m = median(self.base[key])
                    alerts.append(Alert(key[0], key[1], v, round(m, 3), describe(*key, v, m), rule.severity))
            else:
                self.streak[key] = 0
                if learn:
                    self.base[key].append(v)
        return alerts

    def healthy(self, sample: dict) -> bool:
        return not any(self.breaches(k, v) for k, v in sample.items())

    def recovered(self, sample: dict, lead: dict | None, after_fix: bool = False) -> bool:
        """Stricter than `healthy`, on purpose: a signal that dips just under its alert line is still broken.
        The signal that opened the incident has to come at least half way from the alert line back to its baseline.
        Once a fix has run, being 90% of the way down from the peak is enough too. Every other signal only has to leave the alert range,
        because on a busy machine small knock-on effects can linger after the real fault is gone."""
        if not self.healthy(sample):
            return False
        key = (lead["signal"], lead["route"]) if lead else None
        v, b = sample.get(key), self.base.get(key)
        if v is None or not b:
            return True
        rule = RULES[key[0]]
        m, mad = robust(b)
        line = max(rule.min_value, m * rule.min_ratio, m + rule.min_delta, m + 5 * mad)
        # Memory gets more room: a freshly rolled back worker still has to refill its cache.
        half_way = m + (.8 if key[0] == "memory_mb" else .5) * (line - m)
        return v <= (max(half_way, m + .1 * (lead["value"] - m)) if after_fix else half_way)
