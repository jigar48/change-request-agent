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
