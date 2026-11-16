import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  useWorkspace,
  workspaceRequest,
  type Row,
} from "../services/workspace";
export function GlobalSearch() {
  const { token } = useWorkspace();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Row[] | null>(null);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => {
    active.current?.abort();
    setResults(null);
    setError("");
    setQuery("");
    return () => active.current?.abort();
  }, [token]);
  return (
    <form
      className="global-search"
      onSubmit={async (event) => {
        event.preventDefault();
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        setError("");
        setResults(null);
        try {
          const data = await workspaceRequest(
            `/dashboard/search?q=${encodeURIComponent(query)}`,
            token,
            { signal: controller.signal },
          );
          if (!controller.signal.aborted) setResults(data.items);
        } catch (e) {
          if (!controller.signal.aborted) setError((e as Error).message);
        }
      }}
    >
      <input
        aria-label="Search exact transaction reference"
        placeholder="Search reference or UUID ↵"
        minLength={3}
        maxLength={100}
        required
        disabled={!token}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {(results !== null || error) && (
        <div className="search-results">
          <button
            type="button"
            onClick={() => {
              active.current?.abort();
              setResults(null);
              setError("");
            }}
          >
            Close
          </button>
          {error && <p role="alert">{error}</p>}
          {results?.map((row) => (
            <Link
              key={String(row.id)}
              to={`/transactions?record=${encodeURIComponent(String(row.id))}`}
              onClick={() => setResults(null)}
            >
              {String(row.type)} · {String(row.reference)}
            </Link>
          ))}
          {results?.length === 0 && (
            <p>No exact reference match in this workspace.</p>
          )}
        </div>
      )}
    </form>
  );
}
