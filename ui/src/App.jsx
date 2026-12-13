import { useState } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export default function App() {
  const [question, setQuestion] = useState("");
  const [requireApproval, setRequireApproval] = useState(false);
  const [runId, setRunId] = useState(null);
  const [steps, setSteps] = useState([]);
  const [runState, setRunState] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  async function handleAsk(e) {
    e.preventDefault();
    if (!question.trim()) return;
    setLoading(true);
    setError("");
    setSteps([]);
    setRunState(null);
    setCopied(false);

    try {
      const res = await fetch(`${API_BASE}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, require_approval: requireApproval }),
      });
      if (!res.ok) throw new Error(`API error: ${res.status}`);
      const { run_id } = await res.json();
      setRunId(run_id);

      const es = new EventSource(`${API_BASE}/runs/${run_id}/events`);
      es.onmessage = async (ev) => {
        const data = JSON.parse(ev.data);
        if (data.event === "done") {
          es.close();
          const finalRes = await fetch(`${API_BASE}/runs/${run_id}`);
          setRunState(await finalRes.json());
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
        setLoading(false);
      };
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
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
    <div className="container">
      <header>
        <h1>DataLens Agent</h1>
        <p className="subtitle">Ask business questions in plain English. Read-only DuckDB + SQL guardrails.</p>
      </header>

      <form onSubmit={handleAsk} className="ask-form">
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. What is the total revenue by region?"
          disabled={loading}
        />
        <label className="checkbox">
          <input
            type="checkbox"
            checked={requireApproval}
            onChange={(e) => setRequireApproval(e.target.checked)}
          />
          Require HITL approval
        </label>
        <button type="submit" disabled={loading}>
          {loading ? "Analyzing..." : "Ask"}
        </button>
      </form>

      {error && <div className="banner error">{error}</div>}

      {runState?.pending_approval && (
        <div className="banner approval">
          <span>Approval required before running this query.</span>
          <div className="actions">
            <button onClick={() => handleApprove(true)}>Approve</button>
            <button className="danger" onClick={() => handleApprove(false)}>Reject</button>
          </div>
        </div>
      )}

      {steps.length > 0 && (
        <section className="card">
          <h2>Execution Steps</h2>
          <ul className="steps">
            {steps.map((s, i) => (
              <li key={i}>
                <strong>Step {s.step}</strong> [{s.event}]{" "}
                <code>{JSON.stringify(s.detail).slice(0, 140)}</code>
              </li>
            ))}
          </ul>
        </section>
      )}

      {final && (
        <section className={`card behavior-${final.behavior}`}>
          <h2>
            {final.behavior === "refuse"
              ? "Request Refused"
              : final.behavior === "clarify"
              ? "Clarification Needed"
              : "Answer"}
          </h2>
          <p>{final.answer}</p>

          {final.sql && (
            <div className="sql-block">
              <div className="sql-header">
                <span>SQL</span>
                <button type="button" onClick={() => copySql(final.sql)}>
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
                <button type="button" onClick={() => downloadCsv(runState.columns, runState.rows)}>
                  Download CSV
                </button>
              </div>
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
          )}
        </section>
      )}
    </div>
  );
}
