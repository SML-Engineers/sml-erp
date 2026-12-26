import { screen } from "@testing-library/react";

import { mockApi, renderAt, sampleUser } from "../test-utils";
import ExportLinks from "./ExportLinks";

// Owner, 25 Dec 2026: downloading reports is a right of its own; the server refuses it too.
const me = (actions: string[]) => ({ ...sampleUser, access: { ...sampleUser.access, actions } });

test("the download links show only with the Download reports right", () => {
  mockApi({});
  renderAt("/r", <ExportLinks path="/sales/reports/register/" label="Register" />, "/r", { me: me([]) });
  expect(screen.queryByRole("link", { name: "Excel" })).not.toBeInTheDocument();
});

test("with the right, Excel and PDF are offered", () => {
  mockApi({});
  renderAt("/r", <ExportLinks path="/sales/reports/register/" label="Register" />, "/r", { me: me(["download_reports"]) });
  expect(screen.getByRole("link", { name: "Excel" })).toHaveAttribute("href", expect.stringContaining("export=xlsx"));
  expect(screen.getByRole("link", { name: "PDF" })).toBeInTheDocument();
});

test("a download right for one report shows that report's links only (owner, 26 Dec 2026)", () => {
  mockApi({});
  renderAt(
    "/r",
    <>
      <ExportLinks path="/sales/reports/register/" label="Register" />
      <ExportLinks path="/reports/trial-balance/" label="Trial balance" />
      <ExportLinks path="/vouchers/" label="Vouchers" />
    </>,
    "/r",
    { me: me(["download_sales"]) },
  );
  expect(screen.getByRole("group", { name: /Register/ })).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: /Trial balance/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: /Vouchers/ })).not.toBeInTheDocument();
});
