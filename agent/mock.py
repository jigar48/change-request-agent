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
LINK = re.compile(
    r"(?:please )?(?:change|set|update) the banner button link to (/[\w/-]*)\.?", re.IGNORECASE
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

    def understand(
        self, message: str, site_json: str, comments: list[str]
    ) -> tuple[Understanding, None]:
        text = self._latest(message, comments)
        for pattern, reason in REFUSALS:
            if re.search(pattern, text, re.IGNORECASE | re.DOTALL):
                return Understanding(decision="refuse", summary=text, reply=reason), None

        if match := BANNER.fullmatch(text):
            title = match[1].strip()
            summary = f'Change the homepage banner title to "{title}".'
            return Understanding(
                decision="change", summary=summary, reply="", page="/", expected_text=title
            ), None

        if match := LINK.fullmatch(text):
            summary = f"Change the homepage banner button link to {match[1]}."
            return Understanding(decision="change", summary=summary, reply="", page="/"), None

        if match := PRICE.fullmatch(text):
            site = json.loads(site_json)
            for product in site["products"]:
                if product["name"].lower() == match[1].lower():
                    price = f"{site['shop']['currency_symbol']}{float(match[2]):,.2f}"
                    return Understanding(
                        decision="change",
                        summary=f"Change the price of the {product['name']} to {price}.",
                        reply="",
                        page=f"/products/{product['slug']}",
                        expected_text=price,
                    ), None

        question = "Which page should change, and what exactly should it say or look like?"
        return Understanding(decision="question", summary=text, reply=question), None

    @staticmethod
    def _latest(message: str, comments: list[str]) -> str:
        """Mock mode can't combine a message with comments, so the last one said wins."""
        return (comments[-1] if comments else message).strip()

    def edit(
        self, message: str, summary: str, editor: Editor, comments: list[str], feedback: str = ""
    ) -> None:
        text = self._latest(message, comments)
        source = editor.read_file(SITE_JSON)
        site = json.loads(source)
        if match := BANNER.fullmatch(text):
            old = f'"title": {json.dumps(site["banner"]["title"], ensure_ascii=False)}'
            new = f'"title": {json.dumps(match[1].strip(), ensure_ascii=False)}'
        elif match := LINK.fullmatch(text):
            old = f'"button_link": {json.dumps(site["banner"]["button_link"])}'
            new = f'"button_link": {json.dumps(match[1])}'
        elif match := PRICE.fullmatch(text):
            slug = next(p["slug"] for p in site["products"] if p["name"].lower() == match[1].lower())
            # From this product's slug to its price, so the text is unique in the file.
            found = re.search(rf'"slug": "{re.escape(slug)}".*?"price": ([\d.]+)', source, re.DOTALL)
            old = found[0]
            new = old[: found.start(1) - found.start()] + str(float(match[2]))
        else:
            raise BrainError("Mock mode has no rule for this message")
        editor.replace_text(SITE_JSON, old, new)
