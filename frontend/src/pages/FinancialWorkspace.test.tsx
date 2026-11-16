import { parseFinancialJSON } from "../services/financialJson";
import { MemoryRouter } from "react-router-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import {
  OverviewPage,
  CollectionPage,
  exactAmount,
} from "./FinancialWorkspace";
import { WorkspaceProvider, AccessPanel } from "../services/workspace";

it("formats exact minor units beyond JavaScript number precision", () => {
  expect(exactAmount("9007199254740993123", 3)).toBe("9007199254740993.123");
  expect(exactAmount("-1", 2)).toBe("-0.01");
  expect(exactAmount("500", 0)).toBe("500");
});
it("shows authoritative counts and clears them when the session disconnects", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        counts: {
          events: 37,
          reconciliation_runs: 2,
          discrepancies: 3,
          settlements: 4,
        },
        activity: [],
        amounts: [],
        coverage: {},
        tenant: { name: "Actual tenant" },
      }),
    }),
  );
  render(
    <MemoryRouter>
      <WorkspaceProvider>
        <AccessPanel />
        <OverviewPage />
      </WorkspaceProvider>
    </MemoryRouter>,
  );
  expect(screen.queryByText("37")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Workspace access token"), {
    target: { value: "private-session" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByText("37")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Disconnect session" }));
  await waitFor(() => expect(screen.queryByText("37")).not.toBeInTheDocument());
  expect(localStorage.length).toBe(0);
});
it("reports API failure without substituting fabricated records", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
  render(
    <MemoryRouter>
      <WorkspaceProvider>
        <AccessPanel />
        <CollectionPage
          title="Records"
          description="Source evidence"
          sources={[{ label: "Events", path: "/financial-events" }]}
        />
      </WorkspaceProvider>
    </MemoryRouter>,
  );
  fireEvent.change(screen.getByLabelText("Workspace access token"), {
    target: { value: "private-session" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("503");
  expect(
    screen.getByText(/No sample data has been substituted/),
  ).toBeInTheDocument();
});

it("preserves raw JSON financial precision before rendering", () => {
  const record = parseFinancialJSON(
    '{"amount_minor":9007199254740993123,"amount_decimal":0.1234567890123456789,"count":5}',
  );
  expect(record.amount_minor).toBe("9007199254740993123");
  expect(record.amount_decimal).toBe("0.1234567890123456789");
  expect(record.count).toBe(5);
});
