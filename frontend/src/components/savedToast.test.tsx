import { QueryClient, QueryClientProvider, useMutation } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import { savedToastMutationCache } from "../lib/savedToast";
import SavedToast from "./SavedToast";

function Form({ label, fail = false }: { label: string; fail?: boolean }) {
  const save = useMutation({
    mutationFn: async () => {
      if (fail) throw new Error("refused");
      return 1;
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <button type="submit">{label}</button>
      {save.isSuccess && <span>done</span>}
      {save.isError && <span>failed</span>}
    </form>
  );
}

function show(label: string, fail = false) {
  const client = new QueryClient({ mutationCache: savedToastMutationCache() });
  render(
    <QueryClientProvider client={client}>
      <Form label={label} fail={fail} />
      <SavedToast />
    </QueryClientProvider>,
  );
}

// Retest 20-21 Dec 2026: "Save the invoice" and "Save draft" showed nothing.
test("a Save button shows Saved. when the server accepts", async () => {
  show("Save draft");
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Saved.");
});

test("no Saved. when the save is refused", async () => {
  show("Save the invoice", true);
  fireEvent.click(screen.getByRole("button", { name: "Save the invoice" }));
  await screen.findByText("failed");
  expect(screen.queryByRole("status")).toBeNull();
});

test("other buttons, e.g. Approve, do not say Saved.", async () => {
  show("Approve");
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(screen.getByText("done")).toBeInTheDocument());
  expect(screen.queryByRole("status")).toBeNull();
});
