import { screen } from "@testing-library/react";

import { renderAt } from "../test-utils";
import TaxTotals from "./TaxTotals";

const taxes = [
  { name: "SSCL", rate: "2.125", amount: "909.23", on_tax: false },
  { name: "VAT", rate: "18", amount: "7865.35", on_tax: true },
];

// Owner, 25 Dec 2026: for some customers SSCL is inside the unit price. SML's own screen keeps
// the SSCL line and says what the customer's copy shows instead.
test("says what the customer sees when SSCL is inside the unit price", async () => {
  renderAt(
    "/",
    <TaxTotals
      currency="LKR"
      linesTotal="42787.17"
      discountPct="0"
      discountTotal="0"
      subtotal="42787.17"
      taxes={taxes}
      beforeVat="43696.40"
      total="51561.75"
      ssclInPrice
      customerPrices={[{ line: "1", price: "1092.41" }]}
    />,
  );
  expect(await screen.findByText("SSCL 2.125%")).toBeInTheDocument();
  const note = screen.getByRole("note");
  expect(note).toHaveTextContent("SSCL inside the unit prices and no SSCL line: it shows LKR 43,696.40 before VAT");
  expect(note).toHaveTextContent("Unit prices the customer sees: line 1 1,092.41.");
});

test("says nothing more for other customers", async () => {
  renderAt(
    "/",
    <TaxTotals currency="LKR" linesTotal="10" discountPct="0" discountTotal="0" subtotal="10" taxes={taxes} beforeVat="10" total="10" />,
  );
  expect(await screen.findByText("SSCL 2.125%")).toBeInTheDocument();
  expect(screen.queryByRole("note")).toBeNull();
});
