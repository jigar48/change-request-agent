"""What the flow needs from an AI model. ClaudeBrain and MockBrain both provide it."""

from typing import Literal, Protocol

from pydantic import BaseModel, Field, model_validator

from agent.editor import Editor


class BrainError(Exception):
    """The model did not give a usable answer."""

    def __init__(self, message: str, cost_usd: float | None = None):
        super().__init__(message)
        self.cost_usd = cost_usd


class Understanding(BaseModel):
    decision: Literal["change", "question", "refuse"]
    summary: str = Field(description="One plain-English sentence saying what the client wants.")
    reply: str = Field(
        description="For 'question': the question to ask the client. "
        "For 'refuse': the reason. For 'change': an empty string."
    )

    page: str = Field(
        default="/",
        pattern=r"^/(products(/[a-z0-9-]+)?|contact)?$",
        description="The page that best shows the change: /, /products, /products/<slug> or /contact.",
    )
    expected_text: str = Field(
        default="",
        description="For 'change': text a visitor will see on that page after the change and not "
        "before, exactly as displayed. Empty if the change adds no new text, such as a colour.",
    )

    @model_validator(mode="after")
    def reply_is_present_when_needed(self):
        if self.decision != "change" and not self.reply.strip():
            raise ValueError(f"'{self.decision}' needs a reply")
        return self


class Brain(Protocol):
    mode: str

    def understand(
        self, message: str, site_json: str, comments: list[str]
    ) -> tuple[Understanding, float | None]:
        """Decide what to do with a client message. Also returns the cost in USD, if known.

        comments are what the reviewer asked for after seeing earlier versions, oldest first.
        """

    def edit(
        self, message: str, summary: str, editor: Editor, comments: list[str], feedback: str = ""
    ) -> float | None:
        """Make the change through the editor. Returns the cost in USD, if known.

        On a retry the earlier edit is still in place, and feedback says which checks failed.
        """
