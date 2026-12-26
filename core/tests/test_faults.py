import ast
import json
from pathlib import Path

import pytest

from shop import faults as F
from shop import settings

BASE = {p.name: p.read_text() for p in settings.RELEASE_BASE.iterdir() if p.is_file()}
ALL = [(f.key, f.change) for f in F.FAULTS if f.change] + list(F.NOISE.items())


def test_there_are_twenty_scenarios_and_five_buttons():
    assert len(F.FAULTS) == 20 == len(F.BY_KEY)
    assert sum(bool(f.button) for f in F.FAULTS) == 5


@pytest.mark.parametrize("key,change", ALL, ids=[k for k, _ in ALL])
def test_every_change_applies_and_is_valid_code(key, change):
    out = F.apply(BASE, change)
    assert out != BASE or change.up
    json.loads(out["config.json"])
    for name, text in out.items():
        if name.endswith(".py"):
            ast.parse(text)
    assert bool(change.up) == bool(change.down)


def test_the_agent_never_sees_ground_truth():
    """No agent file may mention the control endpoints or scenario module that hold the answers."""
    for f in (Path(__file__).parents[1] / "nightwatch" / "agent").glob("*.py"):
        text = f.read_text()
        assert "_ops/faults" not in text and "shop.faults" not in text and "/api/chaos" not in text
