import random

import pytest
from nightwatch.collector import Derive, quantile
from nightwatch.detector import Detector

ORDERS = ("latency_p95_ms", "/orders")


def warm(d, key=ORDERS, base=4.0, n=45):
    rnd = random.Random(1)
    for _ in range(n):
        assert d.step({key: base + rnd.uniform(-1, 1)}) == []


def test_quantile_interpolates_like_prometheus():
    assert quantile(.5, [(1, 0), (2, 10), (float("inf"), 10)]) == pytest.approx(1.5)
    assert quantile(.99, [(1, 5), (float("inf"), 10)]) == 1
    assert quantile(.5, [(1, 0), (float("inf"), 0)]) is None


def test_alert_needs_several_bad_samples_in_a_row():
    d = Detector()
    warm(d)
    assert d.step({ORDERS: 300}) == []
    assert d.step({ORDERS: 4}) == []       # one spike resets the streak
    assert d.step({ORDERS: 300}) == [] and d.step({ORDERS: 300}) == []
    alert = d.step({ORDERS: 300})[0]
    assert alert.route == "/orders" and "its normal 4ms" in alert.message


def test_big_ratio_on_a_tiny_value_is_not_an_incident():
    d = Detector()
    warm(d, base=2)
    assert all(d.step({ORDERS: 15}) == [] for _ in range(10))


def test_failure_never_becomes_the_baseline():
    d = Detector()
    warm(d)
    before = d.baseline(ORDERS)
    for _ in range(100):
        d.step({ORDERS: 500}, learn=False)
    assert d.baseline(ORDERS) == before


def test_high_but_flat_memory_is_not_a_leak():
    key = ("memory_mb", "")
    flat, climbing = Detector(), Detector()
    for d in (flat, climbing):
        warm(d, key, base=100)
    for _ in range(6):
        flat.step({key: 200})
    assert flat.step({key: 200}) == []
    assert any(climbing.step({key: 200 + i * 5}) for i in range(12))


def test_counters_going_back_to_zero_do_not_produce_negative_rates():
    d = Derive(10)
    k, q = ("http_requests_total", (("route", "/orders"), ("status", "200"))), ("db_query_duration_seconds_count", ())
    d.add({k: 1000, q: 1000}, 100)
    d.add({k: 1050, q: 1050}, 102)
    assert d.add({k: 3, q: 3}, 104) == {}   # restart detected, window cleared
    assert d.add({k: 23, q: 23}, 106)[("requests_per_s", "/orders")] == 10


def test_dipping_under_the_alert_line_is_not_a_recovery():
    """Seen on a real machine: a dropped index settled at 40ms against a normal 13ms, and the incident closed by itself."""
    d = Detector()
    warm(d, base=13)
    assert d.healthy({ORDERS: 40})                      # too low to open a new incident
    lead = {"signal": ORDERS[0], "route": ORDERS[1], "value": 117}
    assert not d.recovered({ORDERS: 40}, lead)          # but far too high to close this one
    assert d.recovered({ORDERS: 15}, lead)


def test_a_huge_spike_that_is_90_percent_gone_counts_as_recovered():
    """Seen on an overloaded machine: 450ms fell to 20ms after the rollback, with other routes still a little slow."""
    d = Detector()
    warm(d)
    lead = {"signal": ORDERS[0], "route": ORDERS[1], "value": 450}
    search = ("latency_p95_ms", "/search")
    assert d.recovered({ORDERS: 20, search: 30}, lead, after_fix=True)
    assert not d.recovered({ORDERS: 20, search: 30}, lead)      # nobody fixed anything, so ask for more proof
    assert not d.recovered({ORDERS: 60}, lead, after_fix=True)


def test_cold_start_does_not_shape_the_baseline():
    d = Detector()
    for _ in range(Detector.WARMUP):
        d.step({ORDERS: 60})
    for _ in range(Detector.MIN_SAMPLES):
        d.step({ORDERS: 5})
    assert d.baseline(ORDERS) == 5
