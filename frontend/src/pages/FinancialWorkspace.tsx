import { useSearchParams } from "react-router-dom";
import { useEffect, useState } from "react";
import {
  useWorkspace,
  workspaceRequest,
  type Row,
} from "../services/workspace";

const text = (value: unknown) =>
  value == null
    ? "—"
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);
export function exactAmount(minor: string, exponent: number) {
  const negative = minor.startsWith("-");
  const digits = minor.replace(/^-/, "").padStart(exponent + 1, "0");
  return `${negative ? "-" : ""}${exponent ? `${digits.slice(0, -exponent)}.${digits.slice(-exponent)}` : digits}`;
}
function Evidence({ value, close }: { value: unknown; close: () => void }) {
  return (
    <aside className="evidence-drawer" aria-label="Record evidence">
      <button onClick={close}>Close ×</button>
      <h2>Source record & evidence</h2>
      <p>Authoritative API projection · identifiers preserve the audit trail</p>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </aside>
  );
}
export function OverviewPage() {
  const { token } = useWorkspace();
  const [data, setData] = useState<Row | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    setData(null);
    setError("");
    if (!token) return;
    const controller = new AbortController();
    workspaceRequest("/dashboard/overview", token, {
      signal: controller.signal,
    })
      .then(setData)
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [token, refresh]);
  const counts = data?.counts as Row | undefined;
  const activity = (data?.activity || []) as Row[];
  const amounts = (data?.amounts || []) as Row[];
  const maximum = Math.max(1, ...activity.map((row) => Number(row.records)));
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">FINANCIAL COMMAND CENTER</span>
          <h1>Dashboard</h1>
          <p>Your operations, grounded in the source of truth.</p>
        </div>
        <button onClick={() => setRefresh(refresh + 1)}>↻ Refresh</button>
      </div>
      <div className="scope-indicator">
        UTC · {text((data?.tenant as Row)?.name || "Server-scoped workspace")} ·{" "}
        {data ? `As of ${text(data.as_of)}` : "Awaiting authenticated data"}
        <span>READ ONLY</span>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="metric-grid">
        {[
          ["events", "Financial events"],
          ["reconciliation_runs", "Reconciliation runs"],
          ["discrepancies", "Discrepancy records"],
          ["settlements", "Settlement batches"],
        ].map(([key, label]) => (
          <article className="metric-card" key={key}>
            <span>{label}</span>
            <strong>{counts ? text(counts[key]) : "—"}</strong>
            <small>
              {counts
                ? "Tenant-scoped records"
                : "Connect to load live records"}
            </small>
          </article>
        ))}
      </div>
      <div className="dashboard-grid">
        <section className="panel">
          <div className="section-heading">
            <h2>Event activity</h2>
            <span>LAST 30 DAYS · UTC</span>
          </div>
          {activity.length ? (
            <div
              className="activity-chart"
              role="img"
              aria-label="Daily financial event record counts"
            >
              {activity.map((row) => (
                <div
                  key={text(row.date)}
                  title={`${text(row.date)}: ${text(row.records)} records`}
                >
                  <span
                    style={{
                      height: `${(Number(row.records) / maximum) * 160}px`,
                    }}
                  />
                  <small>{text(row.date).slice(5, 10)}</small>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty-state">
              {token
                ? "No recorded activity in this window."
                : "Connect your workspace to view actual event activity."}
            </div>
          )}
        </section>
        <section className="panel">
          <h2>Coverage & freshness</h2>
          <dl>
            <dt>Last ingestion</dt>
            <dd>{text(data?.last_ingestion)}</dd>
            <dt>Missing precision records</dt>
            <dd>{text((data?.coverage as Row)?.missing_precision_records)}</dd>
            <dt>Provider completeness</dt>
            <dd>Requires independent verification</dd>
          </dl>
          <p className="muted">
            Record counts do not imply reconciliation, financial verification,
            or trust approval.
          </p>
        </section>
      </div>
      <section className="panel">
        <h2>Observed lifecycle amounts</h2>
        <p className="muted">
          Separated by currency, precision and event type. These observations
          are not revenue or settled funds.
        </p>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Currency</th>
                <th>Lifecycle</th>
                <th>Records</th>
                <th>Observed amount</th>
              </tr>
            </thead>
            <tbody>
              {amounts.map((row, index) => (
                <tr key={index}>
                  <td>{text(row.currency)}</td>
                  <td>{text(row.event_type)}</td>
                  <td>{text(row.records)}</td>
                  <td>
                    {typeof row.observed_minor === "string" &&
                    typeof row.exponent === "number"
                      ? exactAmount(row.observed_minor, row.exponent)
                      : "Unavailable precision"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!amounts.length && <p className="empty-state">No amounts loaded.</p>}
        </div>
      </section>
    </>
  );
}
export function CollectionPage({
  title,
  description,
  sources,
}: {
  title: string;
  description: string;
  sources: { label: string; path: string }[];
}) {
  const { token } = useWorkspace();
  const [source, setSource] = useState(0);
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(0);
  const [filter, setFilter] = useState("");
  const [searchParams] = useSearchParams();
  const record = searchParams.get("record");
  useEffect(() => {
    if (!token || !record || title !== "Transactions") return;
    const controller = new AbortController();
    workspaceRequest(`/financial-events/${encodeURIComponent(record)}`, token, {
      signal: controller.signal,
    })
      .then(setSelected)
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [token, record, title]);
  const endpoint = sources[source]?.path;
  useEffect(() => {
    setRows([]);
    setTotal(0);
    setError("");
    if (!token || !endpoint) return;
    const controller = new AbortController();
    setLoading(true);
    workspaceRequest(`${endpoint}?limit=25&offset=${offset}`, token, {
      signal: controller.signal,
    })
      .then((data) => {
        setRows(data.items || []);
        setTotal(data.total || 0);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [token, endpoint, offset, refresh]);
  const columns = rows.length
    ? Object.keys(rows[0])
        .filter(
          (key) =>
            ![
              "tenant_id",
              "metadata",
              "payload",
              "evidence",
              "input_snapshot",
            ].includes(key),
        )
        .slice(0, 7)
    : [];
  const visible = rows.filter(
    (row) =>
      !filter ||
      JSON.stringify(row).toLowerCase().includes(filter.toLowerCase()),
  );
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">OPERATIONS WORKSPACE</span>
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
        <button onClick={() => setRefresh(refresh + 1)}>↻ Refresh</button>
      </div>
      <div className="tab-bar">
        {sources.map((item, index) => (
          <button
            key={item.path}
            aria-pressed={index === source}
            onClick={() => {
              setSource(index);
              setOffset(0);
              setFilter("");
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
      <section className="panel">
        <div className="section-heading">
          <span>{total} records · server-scoped · UTC</span>
          <input
            aria-label="Filter current page"
            placeholder="Filter this page…"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
        </div>
        {error && <p role="alert">{error}</p>}
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                {columns.map((key) => (
                  <th key={key}>{key.replaceAll("_", " ")}</th>
                ))}
                {!!rows.length && <th>Evidence</th>}
              </tr>
            </thead>
            <tbody>
              {visible.map((row, index) => (
                <tr key={text(row.id || index)}>
                  {columns.map((key) => (
                    <td key={key} title={text(row[key])}>
                      {text(row[key]).slice(0, 85)}
                    </td>
                  ))}
                  <td>
                    <button onClick={() => setSelected(row)}>Inspect</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length && (
          <div className="empty-state">
            {loading
              ? "Loading authoritative records…"
              : token
                ? "No records returned. No sample data has been substituted."
                : "Connect your workspace to inspect actual records."}
          </div>
        )}
        <div className="pagination">
          <button
            disabled={!offset || loading}
            onClick={() => setOffset(Math.max(0, offset - 25))}
          >
            Previous
          </button>
          <span>
            {offset + 1}–{Math.min(offset + 25, total)} of {total} · page filter
            only
          </span>
          <button
            disabled={offset + 25 >= total || loading}
            onClick={() => setOffset(offset + 25)}
          >
            Next
          </button>
        </div>
      </section>
      {selected && (
        <Evidence value={selected} close={() => setSelected(null)} />
      )}
    </>
  );
}
