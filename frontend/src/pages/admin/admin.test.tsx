import { fireEvent, screen, within } from "@testing-library/react";

import type { AccessGrid, UserRecord } from "../../api/admin";
import type { CurrentUser } from "../../api/auth";
import { mockApi, renderAt, sampleUser } from "../../test-utils";
import AccessReviewPage from "./AccessReviewPage";
import UserAccessPage from "./UserAccessPage";
import UsersPage from "./UsersPage";

const admin: CurrentUser = {
  ...sampleUser,
  email: "admin@sml.lk",
  full_name: "Admin",
  access: { areas: { users: ["enter", "manage", "view"] }, actions: [], divisions: "all" },
};

const director: CurrentUser = {
  ...sampleUser,
  access: { areas: { users: ["view"] }, actions: ["confirm_sensitive_grants"], divisions: "all" },
};

const clerk: UserRecord = {
  id: 7,
  email: "clerk@sml.lk",
  full_name: "Nimal Perera",
  is_active: true,
  two_factor_required: false,
  two_factor_enabled: false,
  must_change_password: false,
  all_divisions: false,
  divisions: ["IM"],
  roles: [{ code: "clerk", name: "Accounts Clerk", assigned_at: "", reason: "", conflict_warning: "" }],
  last_login: null,
  date_joined: "2026-10-01T00:00:00Z",
  login_expires_on: "2027-06-30",
  login_expiry_state: "ok",
};

const grid: AccessGrid = {
  user: clerk,
  areas: [
    {
      area: "vouchers",
      label: "Payment vouchers",
      levels: [
        { level: "view", from_roles: true, override: null, effective: true },
        { level: "enter", from_roles: true, override: null, effective: true },
        { level: "approve", from_roles: false, override: null, effective: false },
        { level: "manage", from_roles: false, override: null, effective: false },
      ],
    },
  ],
  actions: [
    {
      action: "record_payment",
      label: "Record supplier payments",
      from_roles: false,
      override: null,
      effective: false,
    },
  ],
};

const accessPageApi = (extra = {}) => ({
  "GET /api/v1/users/7/access/": { body: grid },
  "GET /api/v1/users/7/overrides/": { body: [] },
  "GET /api/v1/users/": { body: [clerk] },
  "GET /api/v1/roles/": {
    body: [
      { id: 1, code: "clerk", name: "Accounts Clerk", description: "", is_standard: true, is_active: true },
      { id: 2, code: "cashier", name: "Cashier / Payment Officer", description: "", is_standard: true, is_active: true },
    ],
  },
  "GET /api/v1/divisions/": { body: [{ id: 2, code: "IM", name: "Plastic Injection Moulding" }] },
  "GET /api/v1/users/7/sections/": { body: { all_sections: true, sections: [] } },
  "GET /api/v1/sections/": { body: [{ id: 1, code: "IM-MLD", name: "Moulding", division: "IM" }] },
  ...extra,
});

test("users list shows people and gives a one-time temporary password", async () => {
  mockApi({
    "GET /api/v1/users/": { body: [clerk] },
    "POST /api/v1/users/": { status: 201, body: { ...clerk, id: 8, email: "new@sml.lk", temporary_password: "Tmp-9x2kLm" } },
  });
  renderAt("/admin/users", <UsersPage me={admin} />);

  expect(await screen.findByRole("link", { name: "Nimal Perera" })).toHaveAttribute("href", "/admin/users/7");
  fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "New Person" } });
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@sml.lk" } });
  fireEvent.change(screen.getByLabelText("Login expires on"), { target: { value: "2027-03-31" } });
  fireEvent.click(screen.getByRole("button", { name: "Create user" }));
  expect(await screen.findByText("Tmp-9x2kLm")).toBeInTheDocument();
  expect(screen.getByText(/stays switched off until you give it roles and divisions/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Set up Nimal Perera now" })).toHaveAttribute("href", "/admin/users/8");
});

test("users without manage access cannot add users", async () => {
  mockApi({ "GET /api/v1/users/": { body: [clerk] } });
  renderAt("/admin/users", <UsersPage me={director} />);
  await screen.findByText("Nimal Perera");
  expect(screen.queryByRole("button", { name: "Create user" })).not.toBeInTheDocument();
});

test("granting access from the grid sends the area, level and reason", async () => {
  const api = mockApi(
    accessPageApi({
      "POST /api/v1/users/7/overrides/": (sent: unknown) => ({
        status: 201,
        body: { id: 1, status: "pending", ...(sent as object) },
      }),
    }),
  );
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");

  fireEvent.click(await screen.findByRole("button", { name: "Payment vouchers: Approve" }));
  fireEvent.change(screen.getByLabelText("Reason", { selector: ".override-form input" }), {
    target: { value: "Cover while the accountant is on leave" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Grant" }));

  expect(await screen.findByText(/takes effect once the Director confirms/)).toBeInTheDocument();
  const call = api.mock.calls.find(([url, init]) => url === "/api/v1/users/7/overrides/" && init?.method === "POST");
  expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({
    effect: "grant",
    area: "vouchers",
    level: "approve",
    reason: "Cover while the accountant is on leave",
  });
});

test("conflicting roles show the warnings and ask for a reason", async () => {
  mockApi(
    accessPageApi({
      "PUT /api/v1/users/7/roles/": {
        status: 400,
        body: {
          detail: "These roles should normally be held by different people. Give a reason to assign them anyway.",
          warnings: ["Accounts Clerk + Cashier / Payment Officer: one person records and pays the same vouchers."],
        },
      },
    }),
  );
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");

  fireEvent.click(await screen.findByRole("checkbox", { name: "Cashier / Payment Officer" }));
  fireEvent.change(screen.getByLabelText("Reason for the new role (the Director sees it)"), { target: { value: "Cover" } });
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(/records and pays the same vouchers/)).toBeInTheDocument();
});

test("an administrator's own account is read-only", async () => {
  mockApi(accessPageApi({ "GET /api/v1/users/7/access/": { body: { ...grid, user: { ...clerk, email: "admin@sml.lk" } } } }));
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");
  expect(await screen.findByText(/Another administrator must change your access/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save roles" })).not.toBeInTheDocument();
});

test("only the Director can record the access review", async () => {
  const review = {
    period: "2026-Q4",
    rows: [
      {
        user_id: 7,
        email: "clerk@sml.lk",
        full_name: "Nimal Perera",
        roles: ["Accounts Clerk"],
        conflicts: [],
        overrides: [],
        pending_sensitive: 0,
        sensitive_access: [],
        last_login: null,
        review: null,
      },
    ],
  };
  mockApi({ "GET /api/v1/access-review/": { body: review } });
  const { unmount } = renderAt("/admin/access-review", <AccessReviewPage me={director} />);
  expect(await screen.findByRole("button", { name: "Confirm" })).toBeInTheDocument();
  expect(screen.getByText("Access review 2026-Q4")).toBeInTheDocument();
  unmount();

  renderAt("/admin/access-review", <AccessReviewPage me={admin} />);
  expect(await screen.findByText("Not reviewed yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Confirm" })).not.toBeInTheDocument();
});

test("copy access says what will change and needs a reason and a second press; the roles then show at once", async () => {
  const cashier: UserRecord = {
    ...clerk,
    id: 9,
    email: "cash@sml.lk",
    full_name: "Sunil Fernando",
    roles: [{ code: "cashier", name: "Cashier / Payment Officer", assigned_at: "", reason: "", conflict_warning: "" }],
  };
  const copied = { ...clerk, roles: cashier.roles };
  let grid2 = grid;
  const api = mockApi(
    accessPageApi({
      "GET /api/v1/users/7/access/": () => ({ body: grid2 }),
      "GET /api/v1/users/": { body: [clerk, cashier] },
      "POST /api/v1/users/7/copy-access/": () => {
        grid2 = { ...grid, user: copied };
        return { body: { user: copied, warnings: [] } };
      },
    }),
  );
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");

  await screen.findByRole("option", { name: "Sunil Fernando (cash@sml.lk)" });
  fireEvent.change(screen.getByLabelText("Copy access from"), { target: { value: "9" } });
  fireEvent.click(screen.getByRole("button", { name: "Copy access" }));
  // Nothing is sent yet: first what will happen, and a reason.
  expect(api.mock.calls.some(([url]) => url === "/api/v1/users/7/copy-access/")).toBe(false);
  const box = screen.getByRole("group", { name: "Check before changing" });
  expect(box).toHaveTextContent("Nimal Perera will get the same roles as Sunil Fernando (Cashier / Payment Officer)");
  expect(box).toHaveTextContent("present roles (Accounts Clerk)");
  const yes = within(box).getByRole("button", { name: "Yes, copy the access" });
  expect(yes).toBeDisabled();
  fireEvent.change(within(box).getByLabelText("Reason (required)"), { target: { value: "Moves to the cash desk" } });
  fireEvent.click(yes);

  // The roles panel shows the copied roles without reloading the page.
  expect(await screen.findByRole("checkbox", { name: "Cashier / Payment Officer", checked: true })).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "Accounts Clerk" })).not.toBeChecked();
  const call = api.mock.calls.find(([url]) => url === "/api/v1/users/7/copy-access/");
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ source_user: 9, reason: "Moves to the cash desk" });
});

// Owner, 16 Nov 2026: the grid of an account not yet switched on looked empty.
test("the grid of a switched-off account says what it will have once switched on", async () => {
  mockApi(accessPageApi({ "GET /api/v1/users/7/access/": { body: { ...grid, inactive: true } } }));
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");
  expect(await screen.findByRole("note")).toHaveTextContent("This account is switched off");
});

test("the grid of an active account has no switched-off note", async () => {
  mockApi(accessPageApi());
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");
  await screen.findByText("Effective access");
  expect(screen.queryByText(/This account is switched off/)).not.toBeInTheDocument();
});

test("a new role needs a reason, and saving says so (testing T38)", async () => {
  const calls = mockApi(accessPageApi({ "PUT /api/v1/users/7/roles/": { body: { roles: ["clerk", "cashier"], warnings: [] } } }));
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");
  fireEvent.click(await screen.findByRole("checkbox", { name: "Cashier / Payment Officer" }));
  const save = screen.getByRole("button", { name: "Save roles" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Reason for the new role (the Director sees it)"), { target: { value: "Leave cover" } });
  fireEvent.click(save);
  expect(await screen.findByRole("status", { name: "Saved." })).toBeInTheDocument();
  expect(calls).toHaveBeenCalledWith(
    "/api/v1/users/7/roles/",
    expect.objectContaining({ body: JSON.stringify({ roles: ["clerk", "cashier"], reason: "Leave cover" }) }),
  );
});

// Login expiry dates (owner, 26 Dec 2026).
test("a new login is made with its expiry date", async () => {
  const api = mockApi({
    "GET /api/v1/users/": { body: [clerk] },
    "POST /api/v1/users/": { status: 201, body: { ...clerk, id: 8, temporary_password: "Tmp-1" } },
  });
  renderAt("/admin/users", <UsersPage me={admin} />);
  await screen.findByText("Nimal Perera");
  fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "New Person" } });
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@sml.lk" } });
  fireEvent.change(screen.getByLabelText("Login expires on"), { target: { value: "2027-03-31" } });
  fireEvent.click(screen.getByRole("button", { name: "Create user" }));
  await screen.findByText("Tmp-1");
  const call = api.mock.calls.find(([url, init]) => url === "/api/v1/users/" && init?.method === "POST");
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({
    email: "new@sml.lk",
    full_name: "New Person",
    login_expires_on: "2027-03-31",
  });
});

test("the users list shows each login's expiry and which still need a date", async () => {
  mockApi({
    "GET /api/v1/users/": {
      body: [
        clerk,
        { ...clerk, id: 8, full_name: "Old Login", login_expires_on: null, login_expiry_state: "missing" },
        { ...clerk, id: 9, full_name: "Gone", login_expires_on: "2026-12-01", login_expiry_state: "expired" },
        { ...clerk, id: 10, full_name: "Admin Person", login_expires_on: null, login_expiry_state: "admin" },
      ],
    },
  });
  renderAt("/admin/users", <UsersPage me={admin} />);
  await screen.findByText("Old Login");
  expect(screen.getByText("2027-06-30")).toBeInTheDocument();
  expect(screen.getByText("No date yet")).toBeInTheDocument();
  expect(screen.getByText("Expired 2026-12-01")).toBeInTheDocument();
  expect(screen.getByText("Never (Admin)")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("1 login has no expiry date yet.");
});

test("the Admin reactivates an expired login by giving a new date", async () => {
  const expired: UserRecord = { ...clerk, login_expires_on: "2026-12-01", login_expiry_state: "expired" };
  const api = mockApi(
    accessPageApi({
      "GET /api/v1/users/7/access/": { body: { ...grid, user: expired } },
      "PATCH /api/v1/users/7/": { body: { ...clerk, login_expires_on: "2027-12-31" } },
    }),
  );
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");

  expect(await screen.findByText(/The login expired on 2026-12-01\. Nimal Perera is told to contact the Admin/)).toBeInTheDocument();
  const button = screen.getByRole("button", { name: "Reactivate with this date" });
  expect(button).toBeDisabled();
  fireEvent.change(screen.getByLabelText("New expiry date"), { target: { value: "2027-12-31" } });
  fireEvent.click(button);

  expect(await screen.findByText("Saved. The login now works until the end of 2027-12-31.")).toBeInTheDocument();
  const call = api.mock.calls.find(([url, init]) => url === "/api/v1/users/7/" && init?.method === "PATCH");
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ login_expires_on: "2027-12-31" });
});

test("an Admin's login shows that it does not expire", async () => {
  mockApi(accessPageApi({ "GET /api/v1/users/7/access/": { body: { ...grid, user: { ...clerk, login_expiry_state: "admin" } } } }));
  renderAt("/admin/users/7", <UserAccessPage me={admin} />, "/admin/users/:id");
  expect(await screen.findByText("This person is an Admin, so their login does not expire.")).toBeInTheDocument();
  expect(screen.queryByLabelText("New expiry date")).not.toBeInTheDocument();
});
