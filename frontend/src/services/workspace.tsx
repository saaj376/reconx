import { parseFinancialJSON } from "./financialJson";
import { createContext, useContext, useState, type ReactNode } from "react";
import { config } from "./config";
export type Row = Record<string, unknown>;
const Workspace = createContext({
  token: "",
  setToken: (_value: string) => {},
});
export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState("");
  return (
    <Workspace.Provider value={{ token, setToken }}>
      {children}
    </Workspace.Provider>
  );
}
export const useWorkspace = () => useContext(Workspace);
export async function workspaceRequest(
  path: string,
  token: string,
  options: RequestInit = {},
) {
  const response = await fetch(`${config.apiBaseUrl}/api/v1${path}`, {
    ...options,
    cache: "no-store",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...options.headers,
    },
  });
  if (!response.ok)
    throw new Error(
      response.status === 401
        ? "Session rejected. Check your access token."
        : response.status === 404
          ? "This service is unavailable in the current environment."
          : `Request failed (${response.status}). No results were substituted.`,
    );
  return typeof response.text === "function"
    ? parseFinancialJSON(await response.text())
    : response.json();
}
export function AccessPanel() {
  const { token, setToken } = useWorkspace();
  const [draft, setDraft] = useState("");
  return (
    <section className="access-panel">
      <div>
        <strong>
          {token ? "Workspace session connected" : "Connect your workspace"}
        </strong>
        <p>
          Access is scoped by the server. Credentials stay in memory and clear
          on reload.
        </p>
      </div>
      {token ? (
        <button onClick={() => setToken("")}>Disconnect session</button>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setToken(draft);
            setDraft("");
          }}
        >
          <input
            aria-label="Workspace access token"
            type="password"
            autoComplete="off"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Access token"
            required
          />
          <button type="submit">Connect</button>
        </form>
      )}
    </section>
  );
}
