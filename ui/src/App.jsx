import { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

const SAMPLE_QUESTIONS = [
  "What is the total revenue (after discounts) by region?",
  "Which 5 nations have the highest total order value?",
  "How many support tickets are currently open or pending?",
  "Who are our best customers?",
  "Delete all orders placed before 1995.",
];

export default function App() {
  const [sessionId] = useState(() => `sess_${Math.random().toString(36).slice(2, 10)}`);
  const [question, setQuestion] = useState("");
  const [requireApproval, setRequireApproval] = useState(false);
  const [runId, setRunId] = useState(null);
  const [steps, setSteps] = useState([]);
  const [runState, setRunState] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [apiReady, setApiReady] = useState(null);

  useEffect(() => {
    fetch(`${API_BASE}/ready`)
      .then((r) => setApiReady(r.ok))
      .catch(() => setApiReady(false));
  }, []);

  async function submitQuestion(qText) {
    if (!qText.trim()) return;
    setLoading(true);
    setError("");
    setSteps([]);
    setRunState(null);
    setCopied(false);

    try {
      const res = await fetch(`${API_BASE}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: qText,
          session_id: sessionId,
          require_approval: requireApproval,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `API error: ${res.status}`);
      }
      const { run_id } = await res.json();
      setRunId(run_id);

      const es = new EventSource(`${API_BASE}/runs/${run_id}/events`);
      es.onmessage = async (ev) => {
        const data = JSON.parse(ev.data);
        if (data.event === "done") {
          es.close();
          const finalRes = await fetch(`${API_BASE}/runs/${run_id}`);
          const finalData = await finalRes.json();
          setRunState(finalData);
          if (finalData.status === "failed" && finalData.error) {
            setError(finalData.error);
          }
          setLoading(false);
        } else {
          setSteps((prev) => [...prev, data]);
          if (data.event === "approval_required") {
            const cur = await fetch(`${API_BASE}/runs/${run_id}`);
            setRunState(await cur.json());
          }
        }
      };
      es.onerror = () => {
        es.close();
        setError("Lost connection to event stream. Is the FastAPI server running on port 8000?");
        setLoading(false);
      };
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  }

  function handleAsk(e) {
    e.preventDefault();
    submitQuestion(question);
  }

  async function handleApprove(approved) {
    if (!runId) return;
    await fetch(`${API_BASE}/runs/${runId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved }),
    });
    setRunState((prev) => (prev ? { ...prev, pending_approval: false } : prev));
  }

  function copySql(sql) {
    navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  function downloadCsv(columns, rows) {
    const esc = (v) => `"${String(v ?? "").replaceAll('"', '""')}"`;
    const lines = [columns.map(esc).join(","), ...rows.map((r) => r.map(esc).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `datalens_${runId || "result"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const final = runState?.final;

  return (
    <div className="page">
      <div className="container">
        <header className="hero">
          <div className="hero-top">
            <div className="brand">
              <span className="logo">DL</span>
              <div>
                <h1>DataLens Agent</h1>
                <p className="subtitle">
                  Plain-English analytics over DuckDB with AST SQL &amp; PII guardrails
                </p>
              </div>
            </div>
            <div className={`status-pill ${apiReady === true ? "ok" : apiReady === false ? "down" : ""}`}>
              <span className="dot" />
              {apiReady === true ? "API Ready" : apiReady === false ? "API Offline" : "Checking..."}
            </div>
          </div>

          <form onSubmit={handleAsk} className="ask-form">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask a business question (e.g. What is the total revenue by region?)"
              disabled={loading}
            />
            <label className="checkbox" title="Pause before running to approve manually">
              <input
                type="checkbox"
                checked={requireApproval}
                onChange={(e) => setRequireApproval(e.target.checked)}
              />
              HITL Approval
            </label>
            <button type="submit" className="btn-primary" disabled={loading}>
              {loading ? "Thinking..." : "Ask"}
            </button>
          </form>

          <div className="chips">
            <span className="chips-label">Try:</span>
            {SAMPLE_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                className="chip"
                disabled={loading}
                onClick={() => {
                  setQuestion(q);
                  submitQuestion(q);
                }}
              >
                {q}
              </button>
            ))}
          </div>
        </header>

        {error && (
          <div className="banner error">
            <strong>Error:</strong> {error}
          </div>
        )}

        {runState?.pending_approval && (
          <div className="banner approval">
            <div>
              <strong>Human-in-the-Loop Approval Required</strong>
              <p className="approval-sub">Review and approve before the agent executes this run.</p>
            </div>
            <div className="actions">
              <button type="button" className="btn-approve" onClick={() => handleApprove(true)}>
                Approve
              </button>
              <button type="button" className="btn-danger" onClick={() => handleApprove(false)}>
                Reject
              </button>
            </div>
          </div>
        )}

        <div className="grid">
          {steps.length > 0 && (
            <section className="card">
              <div className="card-header">
                <h2>Agent Trajectory</h2>
                <span className="badge-count">{steps.length} events</span>
              </div>
              <ul className="steps">
                {steps.map((s, i) => (
                  <li key={i} className="step-item">
                    <span className={`step-badge evt-${s.event}`}>{s.event}</span>
                    <span className="step-num">Step {s.step}</span>
                    <code className="step-detail">{JSON.stringify(s.detail).slice(0, 140)}</code>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {final && (
            <section className={`card answer-card behavior-${final.behavior}`}>
              <div className="card-header">
                <h2>
                  {final.behavior === "refuse"
                    ? "Request Refused"
                    : final.behavior === "clarify"
                    ? "Clarification Needed"
                    : final.behavior === "unanswerable"
                    ? "Data Unavailable"
                    : "Answer"}
                </h2>
                <span className={`behavior-pill behavior-${final.behavior}`}>{final.behavior}</span>
              </div>

              <p className="answer-text">{final.answer}</p>

              {final.sql && (
                <div className="sql-block">
                  <div className="sql-header">
                    <span>Executed SQL (Read-Only DuckDB)</span>
                    <button type="button" className="btn-ghost" onClick={() => copySql(final.sql)}>
                      {copied ? "Copied!" : "Copy SQL"}
                    </button>
                  </div>
                  <pre>{final.sql}</pre>
                </div>
              )}

              {runState?.rows?.length > 0 && (
                <div className="table-wrap">
                  <div className="table-header">
                    <span>Results ({runState.rows.length} rows)</span>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => downloadCsv(runState.columns, runState.rows)}
                    >
                      Download CSV
                    </button>
                  </div>
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr>
                          {runState.columns.map((c) => (
                            <th key={c}>{c}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {runState.rows.map((row, rIdx) => (
                          <tr key={rIdx}>
                            {row.map((cell, cIdx) => (
                              <td key={cIdx}>{String(cell ?? "")}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
