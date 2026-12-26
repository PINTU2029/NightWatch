import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("NW_DATABASE_URL", "postgresql://nw:nw@localhost:5432/nightwatch")
# Read-only login on the watched database. Used by the agent's database tools.
SHOP_RO_URL = os.getenv("NW_SHOP_RO_URL", "postgresql://nightwatch_ro:nightwatch_ro@localhost:5432/shop")
SHOP_URL = os.getenv("SHOP_URL", "http://localhost:8001")
OPS_TOKEN = os.getenv("OPS_TOKEN", "dev-ops-token")
APPROVER_TOKEN = os.getenv("NW_APPROVER_TOKEN", "")
RUNBOOKS = Path(os.getenv("NW_RUNBOOKS_DIR", ROOT.parent / "runbooks"))
BENCH_DIR = Path(os.getenv("NW_BENCH_DIR", ROOT.parent / "bench"))
DASHBOARD_URL = os.getenv("NW_DASHBOARD_URL", "http://localhost:3000")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_MODEL = os.getenv("NW_LLM_MODEL", "")
LLM_PROVIDER = os.getenv("NW_LLM_PROVIDER", "") or (
    "anthropic" if ANTHROPIC_API_KEY else "openai" if OPENAI_API_KEY else "rules")
EMBEDDER = os.getenv("NW_EMBEDDER", "hash")

SCRAPE_S = 2.0
WINDOW_S = 10.0
MAX_STEPS = int(os.getenv("NW_MAX_STEPS", "14"))
INVESTIGATION_TIMEOUT_S = int(os.getenv("NW_INVESTIGATION_TIMEOUT_S", "180"))
# The rules engine answers in milliseconds. This pause only makes its steps readable on screen.
RULES_STEP_DELAY_S = float(os.getenv("NW_RULES_STEP_DELAY_S", "0.7"))
TIMEZONE = os.getenv("NW_TIMEZONE", "UTC")
