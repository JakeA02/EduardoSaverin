"""Project paths and configuration."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
INTERIM_DIR = DATA_DIR / "interim"
CONSENSUS_DIR = DATA_DIR / "consensus"
EIA_DIR = DATA_DIR / "eia"
EIA_ACTUALS_CSV = EIA_DIR / "actuals.csv"
PAPER_DIR = DATA_DIR / "paper"
LOGS_DIR = ROOT / "logs" / "predictions"
DASHBOARD_DIR = ROOT / "dashboard"
WAREHOUSE_PATH = DATA_DIR / "warehouse.duckdb"

EIA_API_KEY = os.getenv("EIA_API_KEY", "")
EIA_BASE_URL = "https://api.eia.gov/v2"

# Interactive Brokers Client Portal Gateway — paper QG only.
# Individual accounts have no OAuth. GitHub Actions talks to an always-on
# gateway (Fly / ibkr_gateway) using IBKR_BASE_URL + IBKR_GATEWAY_TOKEN.
# Log the gateway in with the paper username. Live accounts are refused.
IBKR_BASE_URL = os.getenv("IBKR_BASE_URL") or "https://localhost:5000"
IBKR_ACCOUNT_ID = os.getenv("IBKR_ACCOUNT_ID") or "DUR366397"
IBKR_QG_CONID = os.getenv("IBKR_QG_CONID") or ""
IBKR_GATEWAY_TOKEN = os.getenv("IBKR_GATEWAY_TOKEN") or ""
IBKR_STATUS_PATH = PAPER_DIR / "ibkr_status.json"
IBKR_ORDERS_PATH = PAPER_DIR / "ibkr_orders.csv"

# Tradovate/NinjaTrader demo — real REST API, CME QG. Live host is refused.
TRADOVATE_BASE_URL = os.getenv("TRADOVATE_BASE_URL") or "https://demo.tradovateapi.com/v1"
TRADOVATE_USER = os.getenv("TRADOVATE_USER") or ""
TRADOVATE_PASSWORD = os.getenv("TRADOVATE_PASSWORD") or ""
TRADOVATE_CID = os.getenv("TRADOVATE_CID") or ""
TRADOVATE_SEC = os.getenv("TRADOVATE_SEC") or ""
TRADOVATE_DEVICE_ID = os.getenv("TRADOVATE_DEVICE_ID") or ""
TRADOVATE_ACCOUNT = os.getenv("TRADOVATE_ACCOUNT") or ""
TRADOVATE_SYMBOL = os.getenv("TRADOVATE_SYMBOL") or "QG"
TRADOVATE_APP_ID = os.getenv("TRADOVATE_APP_ID") or "EduardoSaverin"
TRADOVATE_APP_VERSION = os.getenv("TRADOVATE_APP_VERSION") or "0.1"
TRADOVATE_ALLOW_LIVE = (os.getenv("TRADOVATE_ALLOW_LIVE") or "").strip().lower() in {
    "1",
    "true",
    "yes",
}
TRADOVATE_STATUS_PATH = PAPER_DIR / "tradovate_status.json"
TRADOVATE_ORDERS_PATH = PAPER_DIR / "tradovate_orders.csv"

# Kalshi demo — weekly NG event contracts (KXNATGASW). Same RSA keys as kalshi/.
# Demo hosts only. Production is refused unless KALSHI_ALLOW_LIVE=1.
KALSHI_DEMO_BASE_URL = os.getenv("KALSHI_DEMO_BASE_URL") or (
    "https://external-api.demo.kalshi.co/trade-api/v2"
)
KALSHI_DEMO_WS_URL = os.getenv("KALSHI_DEMO_WS_URL") or (
    "wss://external-api-ws.demo.kalshi.co/trade-api/ws/v2"
)
KALSHI_NG_SERIES = os.getenv("KALSHI_NG_SERIES") or "KXNATGASW"
KALSHI_ALLOW_LIVE = (os.getenv("KALSHI_ALLOW_LIVE") or "").strip().lower() in {
    "1",
    "true",
    "yes",
}
KALSHI_NG_STATUS_PATH = PAPER_DIR / "kalshi_ng_status.json"
KALSHI_NG_ORDERS_PATH = PAPER_DIR / "kalshi_ng_orders.csv"

# Maps Platform Weather API (WeatherNext 3). 10k calls/month free.
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "") or os.getenv("GOOGLE_WEATHER_API_KEY", "")

# EIA storage week ends Friday; report released following Thursday 10:30 ET.
STORAGE_BASE_TEMP_F = 65.0

# Census divisions used by CPC degree-day products.
CPC_DIVISIONS = [
    "NEW ENGLAND",
    "EAST NORTH CENTRAL",
    "WEST NORTH CENTRAL",
    "SOUTH ATLANTIC",
    "EAST SOUTH CENTRAL",
    "WEST SOUTH CENTRAL",
    "MOUNTAIN",
    "PACIFIC",
]

# Simplified gas-heating share weights (ACS-inspired; refined via empirical calibration).
DEFAULT_GAS_HEATING_SHARE = {
    "NEW ENGLAND": 0.32,
    "EAST NORTH CENTRAL": 0.72,
    "WEST NORTH CENTRAL": 0.68,
    "SOUTH ATLANTIC": 0.45,
    "EAST SOUTH CENTRAL": 0.42,
    "WEST SOUTH CENTRAL": 0.52,
    "MOUNTAIN": 0.55,
    "PACIFIC": 0.48,
}


def ensure_dirs() -> None:
    for path in (RAW_DIR, INTERIM_DIR, CONSENSUS_DIR, EIA_DIR, PAPER_DIR, LOGS_DIR, DASHBOARD_DIR, DATA_DIR):
        path.mkdir(parents=True, exist_ok=True)
