"""Numbers about each answer (AnswerStat): what it cost and how it ended.

/chat fills in an AnswerTally while it answers and saves it at the end, also
when the answer fails or is stopped. `python -m devmind_api.db.report` sums
them up.
"""

import hashlib
import logging
import time
from dataclasses import dataclass, field

import anyio

from devmind_api.db.database import SessionMaker
from devmind_api.db.models import AnswerStat

logger = logging.getLogger(__name__)


def question_hash(question: str) -> str:
    """The same fingerprint for questions that differ only in case or spacing."""
    words = " ".join(question.lower().split())
    return hashlib.sha256(words.encode()).hexdigest()


@dataclass
class AnswerTally:
    owner_id: str
    model: str
    question: str
    follow_up: bool
    conversation_id: int | None = None
    outcome: str = "stopped"  # unless the answer reaches an end we know
    ai_calls: int = 1  # the first call is counted before the answer starts
    tool_steps: int = 0
    waits: int = 0
    answer_chars: int = 0
    started: float = field(default_factory=time.monotonic)
    saved: bool = False

    async def save(self, sessionmaker: SessionMaker) -> None:
        """Save once. Shielded: when the person stops the answer, the request is
        being cancelled, and without the shield this save would be cancelled
        too. Failing to save is logged, never shown to the person."""
        if self.saved:
            return
        self.saved = True
        stat = AnswerStat(
            owner_id=self.owner_id,
            conversation_id=self.conversation_id,
            outcome=self.outcome,
            model=self.model,
            question_hash=question_hash(self.question),
            follow_up=self.follow_up,
            ai_calls=self.ai_calls,
            tool_steps=self.tool_steps,
            waits=self.waits,
            seconds=round(time.monotonic() - self.started, 2),
            answer_chars=self.answer_chars,
        )
        with anyio.CancelScope(shield=True):
            try:
                async with sessionmaker() as session, session.begin():
                    session.add(stat)
            except Exception:
                logger.exception("Could not save answer stats")
