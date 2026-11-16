import { useEffect, useState } from "react";
import {
  useWorkspace,
  workspaceRequest,
  type Row,
} from "../services/workspace";
export function InvestigatorPage() {
  const { token } = useWorkspace();
  const [query, setQuery] = useState("");
  const [clarification, setClarification] = useState("");
  const [scopeKind, setScopeKind] = useState("transaction_ids");
  const [job, setJob] = useState<Row | null>(null);
  const [events, setEvents] = useState<Row[]>([]);
  const [report, setReport] = useState<Row | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [identifier, setIdentifier] = useState("");
  const id = job?.id as string | undefined;
  useEffect(() => {
    setJob(null);
    setEvents([]);
    setReport(null);
    setError("");
  }, [token]);
  useEffect(() => {
    if (!token || !id) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const update = async () => {
      try {
        const current = await workspaceRequest(`/investigations/${id}`, token, {
          signal: controller.signal,
        });
        setJob(current);
        const progress = await workspaceRequest(
          `/investigations/${id}/events?limit=100`,
          token,
          { signal: controller.signal },
        );
        setEvents(progress.items || []);
        if (
          ["COMPLETED", "WAITING_FOR_REVIEW", "FAILED"].includes(current.status)
        ) {
          try {
            setReport(
              await workspaceRequest(`/investigations/${id}/report`, token, {
                signal: controller.signal,
              }),
            );
          } catch {
            /* A failed job may have no report. Its status/error remain visible. */
          }
        }
        if (["PENDING", "RUNNING"].includes(current.status))
          timer = setTimeout(update, 2000);
      } catch (e) {
        if (!controller.signal.aborted) setError((e as Error).message);
      }
    };
    void update();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [token, id, job?.status]);
  async function action(path: string, payload: Row) {
    setBusy(true);
    setError("");
    try {
      setJob(
        await workspaceRequest(path, token, {
          method: "POST",
          body: JSON.stringify(payload),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">EVIDENCE BEFORE EXPLANATION</span>
          <h1>AI Investigation</h1>
          <p>
            Read-only MCP tools. Bounded reasoning. Every financial finding
            cites backend evidence.
          </p>
        </div>
        <span className="small-tag">HUMAN REVIEW</span>
      </div>
      <div className="dashboard-grid">
        <section className="panel">
          <h2>Start an investigation</h2>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              setReport(null);
              setEvents([]);
              void action("/investigations", {
                query,
                request_key: crypto.randomUUID(),
                scope: {},
              });
            }}
          >
            <label htmlFor="investigation-query">Financial question</label>
            <textarea
              id="investigation-query"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              minLength={5}
              maxLength={2000}
              required
              placeholder="Investigate a settlement UUID, transaction reference, or reporting date…"
            />
            <p className="muted">
              Include canonical identifiers or a reporting date. Missing scope
              requires clarification. Provider notes are treated as untrusted
              data.
            </p>
            <button disabled={!token || busy} type="submit">
              {busy ? "Submitting…" : "Investigate →"}
            </button>
          </form>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              setReport(null);
              setJob({ id: identifier, status: "PENDING" });
            }}
          >
            <label htmlFor="resume-id">Open an existing investigation</label>
            <input
              id="resume-id"
              value={identifier}
              onChange={(event) => setIdentifier(event.target.value)}
              pattern="[0-9a-fA-F-]{36}"
              placeholder="Investigation UUID"
              required
            />
            <button disabled={!token || busy}>Open</button>
          </form>
          {error && <p role="alert">{error}</p>}
        </section>
        <section className="panel" aria-live="polite">
          <h2>Execution progress</h2>
          <p>{String(job?.status || "No active investigation")}</p>
          {job?.error_code ? (
            <p role="alert">{String(job.error_code)}</p>
          ) : null}
          <ol className="timeline">
            {events.map((event) => (
              <li key={String(event.id)}>
                <strong>{String(event.name)}</strong>
                <small>{String(event.timestamp)}</small>
              </li>
            ))}
          </ol>
          {job && (
            <>
              <p>
                Classification:{" "}
                {String(job.classification || "Pending evidence")}
              </p>
              <p className="muted">{String(job.review_reason || "")}</p>
              {job.status === "WAITING_FOR_REVIEW" && (
                <button
                  disabled={busy}
                  onClick={() =>
                    void action(`/investigations/${id}/resume`, {
                      request_key: crypto.randomUUID(),
                      decision: "acknowledge",
                    })
                  }
                >
                  Acknowledge review
                </button>
              )}
              {job.status === "WAITING_FOR_REVIEW" && (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    void action(`/investigations/${id}/resume`, {
                      request_key: crypto.randomUUID(),
                      decision: "clarify",
                      scope: { [scopeKind]: [clarification] },
                    });
                  }}
                >
                  <label htmlFor="clarification-kind">
                    Clarify canonical scope
                  </label>
                  <select
                    id="clarification-kind"
                    value={scopeKind}
                    onChange={(event) => setScopeKind(event.target.value)}
                  >
                    <option value="transaction_ids">Transaction</option>
                    <option value="settlement_ids">Settlement</option>
                    <option value="discrepancy_ids">Discrepancy</option>
                    <option value="reconciliation_run_ids">
                      Reconciliation run
                    </option>
                  </select>
                  <input
                    aria-label="Clarification UUID"
                    value={clarification}
                    onChange={(event) => setClarification(event.target.value)}
                    pattern="[0-9a-fA-F-]{36}"
                    required
                    placeholder="Canonical UUID"
                  />
                  <button disabled={busy}>Submit clarification</button>
                </form>
              )}
              {["PENDING", "RUNNING", "WAITING_FOR_REVIEW"].includes(
                String(job.status),
              ) && (
                <button
                  disabled={busy}
                  onClick={() =>
                    void action(`/investigations/${id}/cancel`, {})
                  }
                >
                  Cancel investigation
                </button>
              )}
            </>
          )}
        </section>
      </div>
      <section className="panel">
        <h2>Evidence-grounded report</h2>
        {report ? (
          <>
            <p>{String(report.executive_summary || "")}</p>
            <p>
              Classification: <strong>{String(report.classification)}</strong>
            </p>
            <h3>Facts, citations, hypotheses & limitations</h3>
            <pre className="report-json">{JSON.stringify(report, null, 2)}</pre>
          </>
        ) : (
          <div className="empty-state">
            Reports appear after backend evidence retrieval and validation.
            Model configuration and an investigator worker are required.
          </div>
        )}
      </section>
    </>
  );
}
