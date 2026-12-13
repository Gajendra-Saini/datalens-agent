"""Short-term session memory: last N turns verbatim + summary of older turns."""

from __future__ import annotations

from pydantic import BaseModel


class TurnRecord(BaseModel):
    """One user/assistant exchange in a conversation."""

    user: str
    assistant: str = ""
    sql: str | None = None


class SessionMemory:
    """Manages multi-turn conversation history with bounded window + older-turn summary."""

    def __init__(self, keep_last_n: int = 3) -> None:
        self.keep_last_n = keep_last_n
        self.turns: list[TurnRecord] = []
        self.summary: str = ""

    def add_turn(self, user: str, assistant: str = "", sql: str | None = None) -> None:
        self.turns.append(TurnRecord(user=user, assistant=assistant, sql=sql))
        self._compact_if_needed()

    def _compact_if_needed(self) -> None:
        if len(self.turns) <= self.keep_last_n:
            return
        overflow = self.turns[: len(self.turns) - self.keep_last_n]
        self.turns = self.turns[-self.keep_last_n :]
        bullets = []
        for t in overflow:
            sql_note = f" (SQL: {t.sql})" if t.sql else ""
            bullets.append(f"- User asked: {t.user}{sql_note} -> {t.assistant[:120]}")
        new_part = "\n".join(bullets)
        self.summary = f"{self.summary}\n{new_part}".strip() if self.summary else new_part

    def format_context(self) -> str:
        """Render session memory for prompt injection."""
        parts: list[str] = []
        if self.summary:
            parts.append(f"Earlier conversation summary:\n{self.summary}")
        if self.turns:
            recent = []
            for idx, t in enumerate(self.turns, start=1):
                line = f"Turn {idx} User: {t.user}"
                if t.sql:
                    line += f"\nTurn {idx} SQL: {t.sql}"
                if t.assistant:
                    line += f"\nTurn {idx} Assistant: {t.assistant}"
                recent.append(line)
            parts.append("Recent turns:\n" + "\n".join(recent))
        return "\n\n".join(parts)
