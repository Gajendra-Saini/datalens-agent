"""Unit tests for P3 retrieval, tool-result compression, context budget, and memory."""

from pathlib import Path

from datalens.llm import Message
from datalens.memory.context_budget import ContextBudgetManager, compress_sql_result
from datalens.memory.definitions import DefinitionStore
from datalens.memory.session import SessionMemory
from datalens.retrieval import CatalogIndex


def test_search_catalog_finds_relevant_tables() -> None:
    idx = CatalogIndex(catalog_path="catalog.yaml", use_sentence_transformers=False)
    res = idx.search("revenue by region and customer orders", top_k=5)
    tables = set(res["tables"].keys())
    assert "orders" in tables or "lineitem" in tables or "region" in tables
    assert "glossary" in res


def test_compress_sql_result_keeps_sample_and_aggregates() -> None:
    rows = [[f"r{i}", float(i * 10)] for i in range(1, 21)]
    compressed = compress_sql_result(["name", "amount"], rows, sample_size=3)
    assert compressed["row_count"] == 20
    assert compressed["truncated"] is True
    assert len(compressed["sample_rows"]) == 3
    assert compressed["numeric_summary"]["amount"]["min"] == 10.0
    assert compressed["numeric_summary"]["amount"]["max"] == 200.0


def test_session_memory_compacts_older_turns() -> None:
    mem = SessionMemory(keep_last_n=2)
    mem.add_turn("How many orders?", "15000", sql="SELECT COUNT(*) FROM orders")
    mem.add_turn(
        "By status?", "F=7304, O=7258", sql="SELECT o_orderstatus, COUNT(*) FROM orders GROUP BY 1"
    )
    mem.add_turn("Only 1995?", "438 fulfilled")
    ctx = mem.format_context()
    assert "Earlier conversation summary:" in ctx
    assert "How many orders?" in ctx
    assert "Recent turns:" in ctx


def test_definition_store_requires_confirmation(tmp_path: Path) -> None:
    store = DefinitionStore(path=tmp_path / "defs.json")
    assert (
        store.set_definition("revenue", "l_extendedprice * (1 - l_discount)", confirmed=False)
        is False
    )
    assert store.get_all() == []

    assert (
        store.set_definition("revenue", "l_extendedprice * (1 - l_discount)", confirmed=True)
        is True
    )
    reloaded = DefinitionStore(path=tmp_path / "defs.json")
    assert len(reloaded.get_all()) == 1
    assert "revenue" in reloaded.format_for_prompt()


def test_context_budget_manager_compresses_old_tools() -> None:
    mgr = ContextBudgetManager(max_prompt_tokens=200)
    msgs = [
        Message(role="system", content="System prompt"),
        Message(role="user", content="Question"),
        Message(role="tool", name="run_sql", content="x" * 1000),
        Message(role="tool", name="run_sql", content="latest result"),
    ]
    fitted = mgr.fit(msgs)
    assert mgr.total_tokens(fitted) <= 200
    assert "latest result" in fitted[-1].content
