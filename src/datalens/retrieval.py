"""In-process semantic retrieval (RAG) over catalog.yaml."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

import numpy as np

from datalens.catalog import load_catalog

_ST_MODEL: Any = None


def _get_st_embedder(model_name: str = "all-MiniLM-L6-v2") -> Callable[[list[str]], np.ndarray]:
    global _ST_MODEL
    if _ST_MODEL is None:
        from sentence_transformers import SentenceTransformer

        try:
            _ST_MODEL = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            _ST_MODEL = SentenceTransformer(model_name)

    def _encode(texts: list[str]) -> np.ndarray:
        vecs = _ST_MODEL.encode(texts, normalize_embeddings=True)
        return np.asarray(vecs, dtype=np.float32)

    return _encode


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


class CatalogIndex:
    """In-process vector index over catalog tables and business glossary."""

    def __init__(
        self,
        catalog_path: str = "catalog.yaml",
        embed_fn: Callable[[list[str]], np.ndarray] | None = None,
        use_sentence_transformers: bool = True,
    ) -> None:
        self.catalog = load_catalog(catalog_path)
        self.docs: list[dict[str, Any]] = []
        self._build_docs()

        if embed_fn is not None:
            self._embed_fn = embed_fn
        elif use_sentence_transformers:
            try:
                self._embed_fn = _get_st_embedder()
            except Exception:
                self._embed_fn = self._bow_embed
        else:
            self._embed_fn = self._bow_embed

        texts = [d["text"] for d in self.docs]
        self.embeddings = self._embed_fn(texts) if texts else np.zeros((0, 1), dtype=np.float32)

    def _build_docs(self) -> None:
        for table_name, info in self.catalog.get("tables", {}).items():
            cols = info.get("columns", {})
            col_text = ", ".join(
                f"{cn} ({ci.get('description', '')})" for cn, ci in cols.items()
            )
            doc_text = f"Table {table_name}: {info.get('description', '')}. Columns: {col_text}"
            self.docs.append({
                "kind": "table",
                "name": table_name,
                "text": doc_text,
                "schema": {
                    "description": info.get("description", ""),
                    "columns": cols,
                },
            })

    def _bow_embed(self, texts: list[str]) -> np.ndarray:
        """Lightweight deterministic bag-of-words fallback for offline/unit tests."""
        if not hasattr(self, "_vocab"):
            vocab_set: set[str] = set()
            for d in self.docs:
                vocab_set.update(_tokenize(d["text"]))
            self._vocab = {tok: idx for idx, tok in enumerate(sorted(vocab_set))}
        dim = max(1, len(self._vocab))
        mat = np.zeros((len(texts), dim), dtype=np.float32)
        for row_idx, txt in enumerate(texts):
            counts = Counter(_tokenize(txt))
            for tok, cnt in counts.items():
                if tok in self._vocab:
                    mat[row_idx, self._vocab[tok]] = float(cnt)
            norm = math.sqrt(float((mat[row_idx] ** 2).sum()))
            if norm > 0:
                mat[row_idx] /= norm
        return mat

    def search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Return the top_k matching tables (with columns) and relevant glossary terms."""
        if not self.docs:
            return {"tables": {}, "glossary": {}}

        q_vec = self._embed_fn([query])[0]
        scores = self.embeddings @ q_vec
        top_indices = np.argsort(-scores)[:top_k]

        matched_tables: dict[str, Any] = {}
        for idx in top_indices:
            doc = self.docs[int(idx)]
            matched_tables[doc["name"]] = {
                "score": round(float(scores[int(idx)]), 4),
                **doc["schema"],
            }

        return {
            "glossary": self.catalog.get("glossary", {}),
            "tables": matched_tables,
        }
