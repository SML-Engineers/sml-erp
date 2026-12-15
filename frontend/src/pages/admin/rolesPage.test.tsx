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
  const save = screen.getByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Reason"), {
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
