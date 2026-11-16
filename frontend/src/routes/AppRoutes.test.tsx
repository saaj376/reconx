import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { AppRoutes } from "./AppRoutes";
import { navigation } from "./navigation";

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((url: string) =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve(
            url.endsWith("/health/database")
              ? { status: "healthy", service: "database" }
              : {
                  name: "ReconX",
                  version: "0.1.0",
                  api_version: "v1",
                  stage: "foundation",
                },
          ),
      }),
    ),
  );
});
it.each(navigation)(
  "renders $label with live workspace access",
  async (item) => {
    render(
      <MemoryRouter initialEntries={[item.path]}>
        <AppRoutes />
      </MemoryRouter>,
    );
    expect(
      screen.getByRole("heading", { name: item.label, level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Connect your workspace")).toBeInTheDocument();
    expect(await screen.findByText("Services connected")).toBeInTheDocument();
  },
);
it("shows unavailable services honestly", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  render(
    <MemoryRouter>
      <AppRoutes />
    </MemoryRouter>,
  );
  expect(await screen.findByText("Services unavailable")).toBeInTheDocument();
});
it("handles unknown routes", async () => {
  render(
    <MemoryRouter initialEntries={["/unknown"]}>
      <AppRoutes />
    </MemoryRouter>,
  );
  expect(
    screen.getByRole("heading", { name: "Page not found" }),
  ).toBeInTheDocument();
  await screen.findByText("Services connected");
});
