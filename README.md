# change-request-agent

An AI agent that handles client website change requests with human approval.

**Work in progress.** So far the agent can edit a test copy of the demo shop. Nothing is published yet.

## Run the demo shop

Needs [uv](https://docs.astral.sh/uv/), git and Docker.

```bash
uv sync
uv run playwright install chromium
uv run python scripts/setup_live.py
docker compose up --build --wait
```

Open <http://localhost:8000>. Edit `workspace/live/content/site.json` and refresh to see the change.

## Send a change request

```bash
uv run python -m agent.cli "Change the homepage banner to 20% OFF." --mock
```

The change appears on the test copy at <http://localhost:8001>. The live shop stays the same.
The agent then runs the shop tests, checks that the change is visible and saves before and after
screenshots in `workspace/screenshots/`. This one is blocked, because the page does not exist:

```bash
uv run python -m agent.cli "Change the banner button link to /sale" --mock
```

Mock mode uses fixed rules and needs no API key. To use Claude, copy `.env.example` to `.env`,
add your key and leave out `--mock`.

Stop everything with `docker compose --profile test down`.

## Run the tests

```bash
uv run pytest
```

The shop tests check `shop/` by default. Set `SHOP_DIR` to check another copy:

```bash
SHOP_DIR=workspace/live uv run pytest tests/shop
```
