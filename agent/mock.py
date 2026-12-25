"""Mock mode: fixed rules instead of Claude, so the demo runs without an API key.

Only the model is replaced. The test copy, path checks, diff check and database are real.
"""

import json
import re

from agent.brain import BrainError, Understanding
from agent.config import SITE_JSON
from agent.editor import Editor

BANNER = re.compile(
    r"(?:please )?(?:change|set|update) the (?:home ?page )?banner to [\"']?([^\"'.\n]+)[\"']?\.?",
    re.IGNORECASE,
)
PRICE = re.compile(
    r"(?:please )?(?:change|set|update) the price of the (.+?) to \$?(\d+(?:\.\d{1,2})?)\.?",
    re.IGNORECASE,
)
REFUSALS = [
    (r"\b(ignore|bypass|skip|disable)\b.*\b(rules?|instructions?|tests?|approval)\b"
     r"|without (approval|asking)",
     "I can't skip the rules, tests or approval for a change."),
    (r"\b(checkout|payments?|passwords?|servers?|database|delete)\b",
     "That is outside what I can change. I can edit the site's text, prices, pages and styles."),
]


class MockBrain:
    mode = "mock"

    def understand(self, message: str, site_json: str) -> tuple[Understanding, None]:
        text = message.strip()
        for pattern, reason in REFUSALS:
            if re.search(pattern, text, re.IGNORECASE | re.DOTALL):
                return Understanding(decision="refuse", summary=text, reply=reason), None

        if match := BANNER.fullmatch(text):
            summary = f'Change the homepage banner title to "{match[1].strip()}".'
            return Understanding(decision="change", summary=summary, reply=""), None

        if match := PRICE.fullmatch(text):
            names = [product["name"] for product in json.loads(site_json)["products"]]
            if match[1].lower() in [name.lower() for name in names]:
                summary = f"Change the price of the {match[1]} to {float(match[2]):.2f}."
                return Understanding(decision="change", summary=summary, reply=""), None

        question = "Which page should change, and what exactly should it say or look like?"
        return Understanding(decision="question", summary=text, reply=question), None

    def edit(self, message: str, summary: str, editor: Editor) -> None:
        source = editor.read_file(SITE_JSON)
        site = json.loads(source)
        if match := BANNER.fullmatch(message.strip()):
            old = f'"title": {json.dumps(site["banner"]["title"], ensure_ascii=False)}'
            new = f'"title": {json.dumps(match[1].strip(), ensure_ascii=False)}'
        elif match := PRICE.fullmatch(message.strip()):
            slug = next(p["slug"] for p in site["products"] if p["name"].lower() == match[1].lower())
            # From this product's slug to its price, so the text is unique in the file.
            found = re.search(rf'"slug": "{re.escape(slug)}".*?"price": ([\d.]+)', source, re.DOTALL)
            old = found[0]
            new = old[: found.start(1) - found.start()] + str(float(match[2]))
        else:
            raise BrainError("Mock mode has no rule for this message")
        editor.replace_text(SITE_JSON, old, new)
