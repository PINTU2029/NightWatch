import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("SHOP_DATABASE_URL", "postgresql://nw:nw@localhost:5432/shop")
RO_USER = os.getenv("SHOP_RO_USER", "nightwatch_ro")
RO_PASSWORD = os.getenv("SHOP_RO_PASSWORD", "nightwatch_ro")
PAYMENTS_URL = os.getenv("PAYMENTS_URL", "http://localhost:8002")
SHOP_URL = os.getenv("SHOP_URL", "http://localhost:8001")
NIGHTWATCH_URL = os.getenv("NIGHTWATCH_URL", "http://localhost:8000")
OPS_TOKEN = os.getenv("OPS_TOKEN", "dev-ops-token")
DATA_DIR = Path(os.getenv("SHOP_DATA_DIR", ROOT / ".data"))
RELEASES_DIR = Path(os.getenv("SHOP_RELEASES_DIR", ROOT / ".releases"))
RELEASE_BASE = ROOT / "release_base"
ORDERS_ROWS = int(os.getenv("SHOP_ORDERS_ROWS", "1000000"))
MEMORY_LIMIT_MB = int(os.getenv("SHOP_MEMORY_LIMIT_MB", "420"))
DISK_QUOTA_MB = int(os.getenv("SHOP_DISK_QUOTA_MB", "256"))
BASE_RPS = float(os.getenv("LOADGEN_RPS", "25"))
