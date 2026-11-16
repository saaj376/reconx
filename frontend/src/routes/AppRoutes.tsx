import { Route, Routes, Link } from "react-router-dom";
import { AppLayout } from "../layouts/AppLayout";
import { ProvidersPage } from "../pages/ProvidersPage";
import { CollectionPage, OverviewPage } from "../pages/FinancialWorkspace";
import { InvestigatorPage } from "../pages/InvestigatorPage";
import { WorkspaceProvider } from "../services/workspace";
const collections = [
  {
    path: "/transactions",
    title: "Transactions",
    description:
      "Canonical lifecycle records. Inspect source references and exact amounts.",
    sources: [
      { label: "Financial events", path: "/financial-events" },
      { label: "Payment references", path: "/payment-references" },
      { label: "Raw records", path: "/raw-events" },
    ],
  },
  {
    path: "/reconciliation",
    title: "Reconciliation",
    description:
      "Deterministic decisions, policies and unresolved matching evidence.",
    sources: [
      { label: "Runs", path: "/reconciliation/runs" },
      { label: "Unmatched", path: "/reconciliation/unmatched" },
      { label: "Ambiguous", path: "/reconciliation/ambiguous" },
      { label: "Conflicts", path: "/reconciliation/conflicts" },
    ],
  },
  {
    path: "/discrepancies",
    title: "Discrepancies",
    description:
      "Reconciliation and financial integrity findings retain their separate classifications.",
    sources: [
      { label: "Matching discrepancies", path: "/discrepancies" },
      {
        label: "Integrity discrepancies",
        path: "/financial-integrity/discrepancies",
      },
      { label: "Pending reviews", path: "/reviews/pending" },
    ],
  },
  {
    path: "/settlements",
    title: "Settlements",
    description:
      "Balance information is never presented as complete settlement evidence.",
    sources: [
      { label: "Batches", path: "/settlements" },
      { label: "Payouts", path: "/payouts" },
      { label: "Integrity runs", path: "/financial-integrity/runs" },
      { label: "Trust evaluations", path: "/trust/evaluations" },
    ],
  },
  {
    path: "/anomalies",
    title: "Anomalies",
    description:
      "Signals support investigation; they do not replace deterministic financial verification.",
    sources: [
      { label: "Findings", path: "/anomalies" },
      { label: "Models", path: "/anomaly-models" },
      { label: "Baselines", path: "/anomalies/baselines" },
      { label: "Rules", path: "/anomalies/rules" },
    ],
  },
  {
    path: "/ingestion",
    title: "Ingestion",
    description:
      "Durable job history, rejected source records and operational recovery evidence.",
    sources: [
      { label: "Jobs", path: "/ingestion/jobs" },
      { label: "Source events", path: "/ingestion/events" },
      { label: "Dead letters", path: "/ingestion/dead-letter" },
    ],
  },
  {
    path: "/settings",
    title: "Settings",
    description:
      "Server-scoped administration and immutable audit evidence. Production approvals remain external.",
    sources: [
      { label: "Audit history", path: "/audit-events" },
      { label: "Trust policies", path: "/trust/policies" },
      { label: "Financial rules", path: "/financial-integrity/rules" },
    ],
  },
];
export function AppRoutes() {
  return (
    <WorkspaceProvider>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<OverviewPage />} />
          {collections.map((page) => (
            <Route
              key={page.path}
              path={page.path}
              element={<CollectionPage {...page} />}
            />
          ))}
          <Route path="/investigation" element={<InvestigatorPage />} />
          <Route path="/providers" element={<ProvidersPage />} />
          <Route
            path="*"
            element={
              <section className="panel">
                <h1>Page not found</h1>
                <Link to="/">Return to Dashboard</Link>
              </section>
            }
          />
        </Route>
      </Routes>
    </WorkspaceProvider>
  );
}
