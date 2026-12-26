import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shop")]
os.environ.setdefault("NW_DATABASE_URL", os.getenv("TEST_DATABASE_URL", "postgresql://nw:nw@localhost:5432/nightwatch_test"))
os.environ["NW_RULES_STEP_DELAY_S"] = "0"
