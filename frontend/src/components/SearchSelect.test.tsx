import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";

import SearchSelect from "./SearchSelect";

const options = [
  { value: "S0001", label: "S0001 Polymer Resins Lanka (Pvt) Ltd" },
  { value: "S0002", label: "S0002 Polychem Traders" },
  { value: "S0003", label: "S0003 Lanka Steel (Pvt) Ltd" },
];

function Box() {
  const [value, setValue] = useState("");
  return (
    <>
      <SearchSelect label="Supplier" options={options} value={value} onChange={setValue} />
      <p>Chosen: {value || "none"}</p>
    </>
  );
}

test("type, then Enter chooses the first match (testing T40)", () => {
  render(<Box />);
  const box = screen.getByRole("combobox", { name: "Supplier" });
  fireEvent.change(box, { target: { value: "poly" } });
  const list = screen.getByRole("listbox", { name: "Supplier" });
  expect(within(list).getAllByRole("option")).toHaveLength(2);
  expect(within(list).getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(box, { key: "Enter" });
  expect(screen.getByText("Chosen: S0001")).toBeInTheDocument();
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});

test("↓ and ↑ move, Enter chooses, Esc closes without choosing", () => {
  render(<Box />);
  const box = screen.getByRole("combobox", { name: "Supplier" });
  // ↓ on a closed box opens it on the first entry.
  fireEvent.keyDown(box, { key: "ArrowDown" });
  const list = screen.getByRole("listbox", { name: "Supplier" });
  expect(within(list).getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(box, { key: "ArrowDown" });
  fireEvent.keyDown(box, { key: "ArrowDown" });
  fireEvent.keyDown(box, { key: "ArrowUp" });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(screen.getByText("Chosen: S0002")).toBeInTheDocument();

  fireEvent.change(box, { target: { value: "steel" } });
  fireEvent.keyDown(box, { key: "Escape" });
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  expect(screen.getByText("Chosen: S0002")).toBeInTheDocument();
});

test("the box shows its title above it, as other fields do (testing T54)", () => {
  render(<Box />);
  const title = screen.getByText("Supplier", { selector: "label" });
  expect(title).toBeVisible();
  expect(screen.getByLabelText("Supplier")).toBe(screen.getByRole("combobox", { name: "Supplier" }));
});

test("hideLabel: where the place already names the box, the title is read out but not shown", () => {
  render(<SearchSelect hideLabel label="Account, line 1" options={options} value="" onChange={() => {}} />);
  expect(screen.getByRole("combobox", { name: "Account, line 1" })).toBeInTheDocument();
  expect(screen.queryByText("Account, line 1")).not.toBeInTheDocument();
});

// Owner, 26 Dec 2026: "a drop down for Find the payee, and the same for all similar places".
test("a click on the box shows the whole list, with what is chosen marked", () => {
  render(<Box />);
  const box = screen.getByRole("combobox", { name: "Supplier" });
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  fireEvent.click(box);
  const list = screen.getByRole("listbox", { name: "Supplier" });
  expect(within(list).getAllByRole("option")).toHaveLength(3);
  fireEvent.mouseDown(within(list).getByRole("option", { name: "S0003 Lanka Steel (Pvt) Ltd" }));
  expect(screen.getByText("Chosen: S0003")).toBeInTheDocument();
  expect(box).toHaveValue("S0003 Lanka Steel (Pvt) Ltd");

  fireEvent.click(box);
  expect(within(screen.getByRole("listbox")).getByRole("option", { name: "S0003 Lanka Steel (Pvt) Ltd" })).toHaveAttribute("aria-selected", "true");
});

test("the ▾ opens and closes the list", () => {
  render(<Box />);
  const arrow = screen.getByRole("button", { name: "Show the list: Supplier" });
  fireEvent.mouseDown(arrow);
  expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(3);
  fireEvent.mouseDown(arrow);
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});

test("a box that cannot be used yet does not open", () => {
  render(<SearchSelect disabled label="Payee" options={options} value="" onChange={() => {}} />);
  const box = screen.getByRole("combobox", { name: "Payee" });
  expect(box).toBeDisabled();
  expect(screen.getByRole("button", { name: "Show the list: Payee" })).toBeDisabled();
  fireEvent.click(box);
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});

test("a list the server searches: what is typed is passed on and the answer shown as it is", () => {
  const typed: string[] = [];
  function Server() {
    const [value, setValue] = useState("");
    const [q, setQ] = useState("");
    // The "server" sends back only the second entry for "x", which a local search would drop.
    const shown = q ? [options[1]] : options;
    return (
      <SearchSelect
        label="Line"
        options={shown}
        value={value}
        onChange={setValue}
        onSearch={(text) => {
          typed.push(text);
          setQ(text);
        }}
      />
    );
  }
  render(<Server />);
  const box = screen.getByRole("combobox", { name: "Line" });
  fireEvent.change(box, { target: { value: "x" } });
  expect(within(screen.getByRole("listbox")).getAllByRole("option").map((o) => o.textContent)).toEqual(["S0002 Polychem Traders"]);
  fireEvent.keyDown(box, { key: "Enter" });
  expect(box).toHaveValue("S0002 Polychem Traders");
  expect(typed).toEqual(["x", ""]); // choosing clears the search again
});
