import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

import "../i18n";
import { INCOTERMS } from "../api/customers";
import en from "../i18n/en.json";
import IncotermMeaning from "./IncotermMeaning";

// Owner, 25 Dec 2026: every delivery term in the list shows what it means once chosen.
function Box() {
  const [term, setTerm] = useState("");
  return (
    <div className="field-with-hint">
      <label>
        Delivery term (Incoterm)
        <select
        value={term}
        aria-describedby={term ? "m" : undefined}
        onChange={(e) => setTerm(e.target.value)}
      >
        <option value="">—</option>
        {INCOTERMS.map((t) => (
          <option key={t} value={t}>
            {t}
          </option>
        ))}
        </select>
      </label>
      <IncotermMeaning id="m" term={term} />
    </div>
  );
}

test("the list holds all eleven delivery terms, each with its meaning", () => {
  expect([...INCOTERMS].sort()).toEqual([
    "CFR",
    "CIF",
    "CIP",
    "CPT",
    "DAP",
    "DDP",
    "DPU",
    "EXW",
    "FAS",
    "FCA",
    "FOB",
  ]);
  for (const term of INCOTERMS)
    expect(en.customers.incotermMeaning[term]).toBeTruthy();
});

test("choosing a term shows what it means under the box, without changing the box's name", () => {
  render(<Box />);
  const box = screen.getByRole("combobox", {
    name: "Delivery term (Incoterm)",
  });
  expect(screen.queryByText(/Seller/)).toBeNull();
  fireEvent.change(box, { target: { value: "CIF" } });
  expect(
    screen.getByText(
      "Like CFR, with the seller also providing minimum marine insurance.",
    ),
  ).toBeVisible();
  expect(
    screen.getByRole("combobox", { name: "Delivery term (Incoterm)" }),
  ).toHaveAccessibleDescription(
    "Like CFR, with the seller also providing minimum marine insurance.",
  );
});
