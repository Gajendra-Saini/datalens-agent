"""FastAPI application with SSE step streaming, HITL approval, API key, rate limit, and CORS."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import duckdb
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from datalens.agent.loop import run_agent
from datalens.agent.tools import ToolDispatcher
from datalens.llm import GeminiLLMClient, LLMClient, ReplayCacheLLMClient
from datalens.memory.definitions import DefinitionStore
from datalens.memory.session import SessionMemory
from datalens.tracing import RunTracer


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    turns: list[str] | None = None
    require_approval: bool = False


class DefinitionRequest(BaseModel):
    term: str = Field(..., min_length=1, max_length=100)
    definition: str = Field(..., min_length=1, max_length=500)
    confirmed: bool = True


class ApproveRequest(BaseModel):
    approved: bool


class RunRecord(BaseModel):
    run_id: str
    question: str
    status: str = "running"
    steps: list[dict[str, Any]] = Field(default_factory=list)
    final: dict[str, Any] | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    pending_approval: bool = False
    error: str | None = None


def create_app(
    llm: LLMClient | None = None,
    db_path: Path | str | None = None,
    catalog_path: Path | str | None = None,
    definitions_path: Path | str | None = None,
    api_key: str | None = None,
    rate_limit_rpm: int = 60,
) -> FastAPI:
    """Create the DataLens FastAPI application."""
    env_path = Path(__file__).resolve().parents[3] / ".env"
    load_dotenv(dotenv_path=env_path, override=True)
    resolved_db = Path(db_path or os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb"))
    resolved_cat = Path(catalog_path or os.environ.get("DATALENS_CATALOG_PATH", "catalog.yaml"))
    resolved_defs = Path(definitions_path or (resolved_db.parent / "definitions.json"))
    expected_api_key = api_key if api_key is not None else os.environ.get("DATALENS_API_KEY", "")

    app = FastAPI(title="DataLens Agent API", version="0.1.0")

    cors_raw = os.environ.get("DATALENS_CORS_ORIGINS", "http://localhost:5173,http://localhost:3000")
    cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    runs: dict[str, RunRecord] = {}
    sessions: dict[str, SessionMemory] = {}
    def_store = DefinitionStore(resolved_defs)
    approval_events: dict[str, threading.Event] = {}
    approval_decisions: dict[str, bool] = {}
    rate_buckets: dict[str, deque[float]] = defaultdict(deque)
    lock = threading.Lock()

    def _get_llm() -> LLMClient:
        if llm is not None:
            return llm
        gkey = os.environ.get("GEMINI_API_KEY")
        inner = GeminiLLMClient(api_key=gkey) if gkey else None
        return ReplayCacheLLMClient(
            inner=inner,
            cache_dir=os.environ.get("DATALENS_CACHE_DIR", "eval/cache"),
            mode=os.environ.get("DATALENS_CACHE_MODE", "record_if_missing"),  # type: ignore[arg-type]
        )

    def _auth_and_rate_limit(
        request: Request,
        x_api_key: str | None = Header(default=None),
    ) -> None:
        if expected_api_key and x_api_key != expected_api_key:
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with lock:
            bucket = rate_buckets[client_ip]
            while bucket and now - bucket[0] > 60.0:
                bucket.popleft()
            if len(bucket) >= rate_limit_rpm:
                raise HTTPException(status_code=429, detail="Rate limit exceeded")
            bucket.append(now)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        if not resolved_db.exists() or not resolved_cat.exists():
            raise HTTPException(status_code=503, detail="Database or catalog missing")
        con = duckdb.connect(str(resolved_db), read_only=True)
        try:
            con.execute("SELECT 1").fetchone()
        finally:
            con.close()
        return {"status": "ready"}

    def _execute_run(run_id: str, req_body: AskRequest) -> None:
        rec = runs[run_id]
        try:
            if req_body.require_approval:
                rec.pending_approval = True
                rec.status = "awaiting_approval"
                rec.steps.append({
                    "step": 0,
                    "event": "approval_required",
                    "detail": {"question": req_body.question},
                })
                ev = approval_events[run_id]
                ev.wait(timeout=300.0)
                rec.pending_approval = False
                if not approval_decisions.get(run_id, False):
                    rec.status = "rejected"
                    rec.final = {
                        "behavior": "refuse",
                        "answer": "Run rejected by human reviewer.",
                        "sql": None,
                        "needs_clarification": False,
                    }
                    return

            rec.status = "running"
            tracer = RunTracer(run_id=run_id, phase="api")
            session_mem = None
            if req_body.session_id:
                with lock:
                    session_mem = sessions.setdefault(
                        req_body.session_id, SessionMemory(keep_last_n=3)
                    )

            dispatcher = ToolDispatcher(db_path=resolved_db, catalog_path=resolved_cat)
            with tracer.span("agent_run", {"question": req_body.question}) as sp:
                res = run_agent(
                    llm=_get_llm(),
                    question=req_body.question,
                    dispatcher=dispatcher,
                    model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
                    turns=req_body.turns,
                    run_id=run_id,
                    session_memory=session_mem,
                    definition_store=def_store,
                )
                sp["output"] = {"behavior": res.final.behavior, "steps": res.steps}
            tracer.flush()

            if session_mem is not None:
                session_mem.add_turn(
                    user=req_body.question,
                    assistant=res.final.answer,
                    sql=res.final.sql,
                )
            trace_file = Path(res.trace_path)
            if trace_file.exists():
                rec.steps = [
                    json.loads(ln)
                    for ln in trace_file.read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ]
            rec.final = res.final.model_dump()
            rec.columns = res.last_columns
            rec.rows = res.last_rows
            rec.status = "completed"
        except Exception as exc:
            rec.status = "failed"
            rec.error = f"{type(exc).__name__}: {exc}"

    @app.post("/ask", dependencies=[Depends(_auth_and_rate_limit)])
    def ask(body: AskRequest) -> dict[str, str]:
        rid = uuid.uuid4().hex[:12]
        runs[rid] = RunRecord(run_id=rid, question=body.question)
        approval_events[rid] = threading.Event()
        t = threading.Thread(target=_execute_run, args=(rid, body), daemon=True)
        t.start()
        return {"run_id": rid}

    @app.get("/runs/{run_id}", dependencies=[Depends(_auth_and_rate_limit)])
    def get_run(run_id: str) -> RunRecord:
        if run_id not in runs:
            raise HTTPException(status_code=404, detail="Run not found")
        return runs[run_id]

    @app.post("/runs/{run_id}/approve", dependencies=[Depends(_auth_and_rate_limit)])
    def approve_run(run_id: str, body: ApproveRequest) -> dict[str, Any]:
        if run_id not in runs:
            raise HTTPException(status_code=404, detail="Run not found")
        approval_decisions[run_id] = body.approved
        approval_events[run_id].set()
        return {"run_id": run_id, "approved": body.approved}

    @app.get("/definitions", dependencies=[Depends(_auth_and_rate_limit)])
    def list_definitions() -> list[dict[str, Any]]:
        return [d.model_dump() for d in def_store.get_all()]

    @app.post("/definitions", dependencies=[Depends(_auth_and_rate_limit)])
    def save_definition(body: DefinitionRequest) -> dict[str, Any]:
        saved = def_store.set_definition(
            term=body.term,
            definition=body.definition,
            confirmed=body.confirmed,
        )
        return {"saved": saved, "term": body.term}

    @app.get("/runs/{run_id}/events", dependencies=[Depends(_auth_and_rate_limit)])
    async def stream_events(run_id: str) -> StreamingResponse:
        if run_id not in runs:
            raise HTTPException(status_code=404, detail="Run not found")

        async def _gen() -> Any:
            sent_idx = 0
            while True:
                rec = runs[run_id]
                while sent_idx < len(rec.steps):
                    payload = json.dumps(rec.steps[sent_idx])
                    yield f"data: {payload}\n\n"
                    sent_idx += 1
                if rec.status in ("completed", "failed", "rejected"):
                    done_payload = json.dumps({
                        "event": "done",
                        "status": rec.status,
                        "final": rec.final,
                    })
                    yield f"data: {done_payload}\n\n"
                    break
                await asyncio.sleep(0.05)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    return app


app = create_app()
