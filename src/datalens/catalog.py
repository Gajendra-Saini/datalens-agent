"""Data catalog loader and schema formatter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def load_catalog(catalog_path: Path | str = "catalog.yaml") -> dict[str, Any]:
    """Load catalog.yaml into a dictionary."""
    return yaml.safe_load(Path(catalog_path).read_text(encoding="utf-8"))


def format_full_schema(catalog: dict[str, Any]) -> str:
    """Format the full database schema and business glossary as plain text."""
    lines: list[str] = ["## Business Glossary"]
    for term, definition in catalog.get("glossary", {}).items():
        lines.append(f"- {term}: {definition}")

    lines.append("\n## Tables")
    for table_name, table_info in catalog.get("tables", {}).items():
        desc = table_info.get("description", "")
        lines.append(f"\n### {table_name}: {desc}")
        for col_name, col_info in table_info.get("columns", {}).items():
            ctype = col_info.get("type", "ANY")
            cdesc = col_info.get("description", "")
            pii_tag = " [PII]" if col_info.get("pii") else ""
            lines.append(f"  - {col_name} ({ctype}){pii_tag}: {cdesc}")
    return "\n".join(lines)
