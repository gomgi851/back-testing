"""Runtime configuration, all overridable through environment variables."""

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

DATA_DIR = Path(os.environ.get("BT_DATA_DIR", BACKEND_DIR / "data"))
DB_PATH = DATA_DIR / "cache.sqlite3"

# Built frontend (vite build output). Served by FastAPI when present.
STATIC_DIR = Path(os.environ.get("BT_STATIC_DIR", PROJECT_DIR / "frontend" / "dist"))

# How long downloaded price history is considered fresh.
PRICE_TTL_HOURS = float(os.environ.get("BT_PRICE_TTL_HOURS", "12"))
# How long the searchable symbol list is considered fresh.
SYMBOL_TTL_HOURS = float(os.environ.get("BT_SYMBOL_TTL_HOURS", "168"))

# Request limits.
MAX_PORTFOLIOS = 3
MAX_ASSETS = 25
MAX_BENCHMARKS = 5

# Set BT_SKIP_SYMBOL_REFRESH=1 to avoid network calls for the symbol list (tests).
SKIP_SYMBOL_REFRESH = os.environ.get("BT_SKIP_SYMBOL_REFRESH") == "1"

# Collect the default Korean shareholder-return ranking (last 5 years) in the background at
# startup so the ranking page opens instantly. Set BT_PREWARM_RANKING=0 to turn it off.
PREWARM_RANKING = os.environ.get("BT_PREWARM_RANKING", "1") == "1"

# Keep recently viewed symbols and the group data fresh in the background. Set BT_REFRESH=0 to turn it off.
REFRESH = os.environ.get("BT_REFRESH", "1") == "1"
