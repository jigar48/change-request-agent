from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"

# The only folders, relative to the shop, that a change request may touch.
ALLOWED_FOLDERS = ("content", "templates", "static")
SITE_JSON = "content/site.json"

DEFAULT_MODEL = "claude-sonnet-5-6"
# Limits for each call to Claude. The spending cap is an estimate made by the SDK.
MAX_TURNS = 15
MAX_BUDGET_USD = 0.50

# How many times the agent may try again after failing the checks.
MAX_RETRIES = 2

LIVE_URL = "http://localhost:8000"
TEST_URL = "http://localhost:8001"
REVIEW_PORT = 8080
REVIEW_URL = f"http://localhost:{REVIEW_PORT}"
