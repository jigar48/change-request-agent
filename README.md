# change-request-agent

An AI agent that handles client website change requests with human approval.

**Work in progress.** Only the demo shop exists so far.

## Run the demo shop

Needs [uv](https://docs.astral.sh/uv/), git and Docker.

```bash
uv sync
uv run python scripts/setup_live.py
docker compose up --build --wait
```

Open <http://localhost:8000>. Edit `workspace/live/content/site.json` and refresh to see the change.

## Run the tests

```bash
uv run pytest
```

The shop tests check `shop/` by default. Set `SHOP_DIR` to check another copy:

```bash
SHOP_DIR=workspace/live uv run pytest tests/shop
```
