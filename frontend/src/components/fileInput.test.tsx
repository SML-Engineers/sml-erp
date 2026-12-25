import { createEvent, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

import FileInput, { accepts, kindNames, stopStrayFileDrops } from "./FileInput";

function Box({ accept, multiple, disabled }: { accept?: string; multiple?: boolean; disabled?: boolean }) {
  const [names, setNames] = useState<string[]>([]);
  return (
    <>
      <label>
        Scan
        <FileInput
          accept={accept}
          multiple={multiple}
          disabled={disabled}
          onChange={(e) => {
            setNames(Array.from(e.target.files ?? []).map((f) => f.name));
            e.target.value = "";
          }}
        />
      </label>
      <p>Got: {names.join(", ") || "nothing"}</p>
    </>
  );
}

const hint = () => document.querySelector<HTMLElement>(".drop-hint")!;

const pdf = new File(["%PDF"], "invoice.pdf", { type: "application/pdf" });
const sheet = new File(["x"], "Trial Balance.XLSX", { type: "" });
const photo = new File(["x"], "bag.jpg", { type: "image/jpeg" });

function dropOn(files: File[]) {
  const zone = hint().parentElement!;
  fireEvent.drop(zone, { dataTransfer: { files, types: ["Files"] } });
  return zone;
}

test("a file dropped on the box reaches the page as if it had been chosen", () => {
  render(<Box accept="image/jpeg,image/png,application/pdf" />);
  expect(hint()).toHaveAttribute("data-hint", "Drop a file here, or choose one:");
  dropOn([pdf]);
  expect(screen.getByText("Got: invoice.pdf")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("a file of the wrong kind is refused with a message, and the page gets nothing", () => {
  render(<Box accept=".xlsx" />);
  dropOn([pdf]);
  expect(screen.getByRole("alert")).toHaveTextContent("“invoice.pdf” cannot be used here. This box takes XLSX files.");
  expect(screen.getByText("Got: nothing")).toBeInTheDocument();
  // The right kind then goes through and clears the message; the name's case does not matter.
  dropOn([sheet]);
  expect(screen.getByText("Got: Trial Balance.XLSX")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("several files on a box that takes one are refused", () => {
  render(<Box accept="application/pdf,image/*" />);
  dropOn([pdf, photo]);
  expect(screen.getByRole("alert")).toHaveTextContent("Drop one file at a time here.");
  expect(screen.getByText("Got: nothing")).toBeInTheDocument();
});

test("a box that takes several files takes them all", () => {
  render(<Box accept="application/pdf,image/*" multiple />);
  expect(hint()).toHaveAttribute("data-hint", "Drop files here, or choose them:");
  dropOn([pdf, photo]);
  expect(screen.getByText("Got: invoice.pdf, bag.jpg")).toBeInTheDocument();
});

test("a switched-off box takes nothing", () => {
  render(<Box accept="application/pdf" disabled />);
  dropOn([pdf]);
  expect(screen.getByText("Got: nothing")).toBeInTheDocument();
});

test("the button still works as before and keeps its label", () => {
  render(<Box accept="application/pdf" />);
  // The hint is not part of the field's name.
  const input = screen.getByLabelText("Scan") as HTMLInputElement;
  expect(input.type).toBe("file");
  fireEvent.change(input, { target: { files: [pdf] } });
  expect(screen.getByText("Got: invoice.pdf")).toBeInTheDocument();
});

test("the kinds a box takes are read as people know them", () => {
  expect(kindNames("image/jpeg,image/png,application/pdf")).toBe("JPG, PNG, PDF");
  expect(kindNames(".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")).toBe("XLSX");
  expect(kindNames("application/pdf,image/jpeg,image/png,.dwg,.dxf")).toBe("PDF, JPG, PNG, DWG, DXF");
  expect(accepts("image/*,application/pdf", photo)).toBe(true);
  expect(accepts(".pdf,.xlsx,.csv", new File(["x"], "STATEMENT.CSV"))).toBe(true);
  expect(accepts(".pdf,.xlsx,.csv", photo)).toBe(false);
  expect(accepts(undefined, photo)).toBe(true);
});

test("a file dropped outside any box is not opened by the browser in place of the ERP", () => {
  const target = new EventTarget() as unknown as Window;
  stopStrayFileDrops(target);
  const stray = createEvent.drop(document.body, { dataTransfer: { files: [pdf], types: ["Files"] } });
  (target as unknown as EventTarget).dispatchEvent(stray);
  expect(stray.defaultPrevented).toBe(true);
  // Dragging text (not files) is left alone.
  const text = createEvent.drop(document.body, { dataTransfer: { types: ["text/plain"] } });
  (target as unknown as EventTarget).dispatchEvent(text);
  expect(text.defaultPrevented).toBe(false);
});
