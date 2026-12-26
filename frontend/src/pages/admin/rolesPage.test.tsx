import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { RoleActions } from "../../api/admin";
import { mockApi, renderAt } from "../../test-utils";
import RolesPage from "./RolesPage";

afterEach(() => vi.restoreAllMocks());

const before: RoleActions = {
  actions: [{ action: "raise_purchase_requests", label: "Raise purchase requests" }],
  roles: [
    { code: "planner", name: "Production planner", is_standard: true, actions: [] },
    { code: "stores", name: "Stores", is_standard: true, actions: ["raise_purchase_requests"] },
  ],
  per_person_only: [{ action: "approve_payments", label: "Approve payments" }],
  reports: [
    { key: "financial", label: "Financial reports", see: "report_financial", download: "download_financial" },
    { key: "tax", label: "Tax reports", see: "report_tax", download: "download_tax" },
  ],
};

it("gives a special action to a whole role, with a reason", async () => {
  const sent: unknown[] = [];
  mockApi({
    "GET /api/v1/roles/actions/": { body: before },
    "PUT /api/v1/roles/actions/": (body) => {
      sent.push(body);
      return {
        body: {
          ...before,
          roles: before.roles.map((r) =>
            r.code === "planner" ? { ...r, actions: ["raise_purchase_requests"] } : r,
          ),
        },
      };
    },
  });
  renderAt("/admin/roles", <RolesPage />);
  const box = await screen.findByRole("checkbox", { name: "Raise purchase requests: Production planner" });
  expect(box).not.toBeChecked();
  expect(screen.getByText("Approve payments")).toBeInTheDocument();
  fireEvent.click(box);
  const save = screen.getAllByRole("button", { name: "Save" })[0];
  expect(save).toBeDisabled();
  fireEvent.change(screen.getAllByLabelText("Reason")[0], {
    target: { value: "Planners raise requests for orders" },
  });
  fireEvent.click(save);
  await waitFor(() => expect(screen.getAllByText("Has it")).toHaveLength(2));
  expect(sent).toEqual([
    {
      role: "planner",
      action: "raise_purchase_requests",
      on: true,
      reason: "Planners raise requests for orders",
    },
  ]);
});

it("sets many report rights of one role together, with one reason (owner, 26 Dec 2026)", async () => {
  const sent: unknown[] = [];
  const withReports: RoleActions = {
    ...before,
    actions: [...before.actions, { action: "report_tax", label: "See report: Tax reports" }],
    roles: before.roles.map((r) => (r.code === "planner" ? { ...r, actions: ["report_tax"] } : r)),
  };
  mockApi({
    "GET /api/v1/roles/actions/": { body: withReports },
    "PUT /api/v1/roles/planner/report-rights/": (body) => {
      sent.push(body);
      return { body: withReports };
    },
  });
  renderAt("/admin/roles", <RolesPage />);
  // Report rights are not in the long list of special actions.
  await screen.findByRole("checkbox", { name: "Raise purchase requests: Production planner" });
  expect(screen.queryByRole("option", { name: "See report: Tax reports" })).toBeNull();
  expect(screen.getByRole("checkbox", { name: "See: Tax reports" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "See: Financial reports" })).not.toBeChecked();
  // Download ticks See too.
  fireEvent.click(screen.getByRole("checkbox", { name: "Download: Financial reports" }));
  expect(screen.getByRole("checkbox", { name: "See: Financial reports" })).toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: "Download: Tax reports" }));
  expect(screen.getByText("3 changes for Production planner.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Planner downloads these" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({
    changes: [
      { action: "download_financial", on: true },
      { action: "report_financial", on: true },
      { action: "download_tax", on: true },
    ],
    reason: "Planner downloads these",
  });
});
