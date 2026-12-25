import { fireEvent, screen } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import { PrintLink } from "./PrintLink";

const CHOICES = "GET /api/v1/print-templates/tax_invoice/choices/";

test("with one template the link prints the default and offers no choice", async () => {
  mockApi({ [CHOICES]: { body: { templates: [{ id: 1, name: "Main", is_default: true }] } } });
  renderAt("/", <PrintLink document="tax_invoice" href="/api/v1/tax-invoices/5/pdf/">Print</PrintLink>);
  expect(await screen.findByRole("link", { name: "Print" })).toHaveAttribute("href", "/api/v1/tax-invoices/5/pdf/");
  expect(screen.queryByLabelText("Print with")).not.toBeInTheDocument();
});

test("with several templates the person printing picks one", async () => {
  mockApi({
    [CHOICES]: {
      body: {
        templates: [
          { id: 1, name: "Main", is_default: true },
          { id: 4, name: "Export", is_default: false },
        ],
      },
    },
  });
  renderAt("/", <PrintLink document="tax_invoice" href="/api/v1/tax-invoices/5/pdf/">Print</PrintLink>);
  const picker = await screen.findByLabelText("Print with");
  expect(picker).toHaveValue("1");
  fireEvent.change(picker, { target: { value: "4" } });
  expect(screen.getByRole("link", { name: "Print" })).toHaveAttribute("href", "/api/v1/tax-invoices/5/pdf/?template=4");
});
