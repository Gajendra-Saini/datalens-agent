"""Long-term memory for user-confirmed business definitions."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel


class SavedDefinition(BaseModel):
    term: str
    definition: str
    confirmed: bool = True


class DefinitionStore:
    """Persistent JSON store for user-confirmed metric/business definitions."""

    def __init__(self, path: Path | str = "data/definitions.json") -> None:
        self.path = Path(path)
        self._items: dict[str, SavedDefinition] = {}
        self.load()

    def load(self) -> None:
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self._items = {k: SavedDefinition.model_validate(v) for k, v in raw.items()}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v.model_dump() for k, v in sorted(self._items.items())}
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def set_definition(self, term: str, definition: str, confirmed: bool = False) -> bool:
        """Save a definition only if confirmed=True. Returns True if persisted."""
        if not confirmed:
            return False
        key = term.strip().lower()
        self._items[key] = SavedDefinition(
            term=term.strip(), definition=definition.strip(), confirmed=True
        )
        self.save()
        return True

    def get_all(self) -> list[SavedDefinition]:
        return list(self._items.values())

    def format_for_prompt(self) -> str:
        if not self._items:
            return ""
        lines = ["Saved business definitions (user-confirmed):"]
        for item in self._items.values():
            lines.append(f"- {item.term}: {item.definition}")
        return "\n".join(lines)
