import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";

import type { SearchAnswer } from "../api/search";
import { mockApi } from "../test-utils";
import GlobalSearch from "./GlobalSearch";

const answer: SearchAnswer = {
  query: "unilever",
  groups: [
    {
      key: "customers",
      results: [{ id: 3, title: "Unilever Sri Lanka", subtitle: "C0003", status: "", date: null, url: "/customers?q=C0003&open=3" }],
      more: false,
    },
    {
      key: "quotations",
      results: [
        { id: 9, title: "QWS2612001", subtitle: "Unilever Sri Lanka (C0003)", status: "Draft", date: "2026-12-20", url: "/quotations/9" },
        { id: 8, title: "QWS2611004", subtitle: "Unilever Sri Lanka (C0003)", status: "Approved", date: "2026-11-02", url: "/quotations/8" },
      ],
      more: true,
    },
  ],
};

function renderSearch() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <GlobalSearch />
        <Routes>
          <Route path="/" element={<p>Home page</p>} />
          <Route path="/quotations/:id" element={<p>Quotation page</p>} />
          <Route path="/customers" element={<p>Customers page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("typing finds records grouped by kind, and choosing one opens it", async () => {
  mockApi({ "GET /api/v1/search/?q=unilever": { body: answer } });
  renderSearch();
  const box = screen.getByRole("combobox", { name: "Search everything" });
  fireEvent.change(box, { target: { value: "unilever" } });

  const results = await screen.findByRole("listbox", { name: "Search results" });
  expect(await within(results).findByRole("region", { name: "Customers" })).toBeInTheDocument();
  const quotations = within(results).getByRole("region", { name: "Quotations" });
  expect(within(quotations).getByText("Draft")).toBeInTheDocument();
  expect(within(quotations).getAllByText(/^Unilever Sri Lanka \(C0003\) · /)).toHaveLength(2);

  fireEvent.click(within(quotations).getByRole("option", { name: /QWS2612001/ }));
  expect(await screen.findByText("Quotation page")).toBeInTheDocument();
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});

test("arrow keys and Enter open a result without the mouse", async () => {
  mockApi({ "GET /api/v1/search/?q=unilever": { body: answer } });
  renderSearch();
  const box = screen.getByRole("combobox", { name: "Search everything" });
  fireEvent.change(box, { target: { value: "unilever" } });
  await screen.findByRole("option", { name: /QWS2612001/ });
  fireEvent.keyDown(box, { key: "ArrowDown" });
  expect(screen.getByRole("option", { name: /QWS2612001/ })).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(box, { key: "Enter" });
  expect(await screen.findByText("Quotation page")).toBeInTheDocument();
});

test("one letter does not search; more of one kind can be asked for", async () => {
  const calls = mockApi({
    "GET /api/v1/search/?q=unilever": { body: answer },
    "GET /api/v1/search/?q=unilever&kind=quotations": { body: { query: "unilever", groups: [answer.groups[1]] } },
  });
  renderSearch();
  const box = screen.getByRole("combobox", { name: "Search everything" });
  fireEvent.change(box, { target: { value: "u" } });
  expect(screen.getByText("Type at least 2 letters or numbers.")).toBeInTheDocument();
  expect(calls).not.toHaveBeenCalled();

  fireEvent.change(box, { target: { value: "unilever" } });
  fireEvent.click(await screen.findByRole("button", { name: "More Quotations" }));
  expect(await screen.findByRole("button", { name: "Back to every kind" })).toBeInTheDocument();
  expect(calls).toHaveBeenCalledWith("/api/v1/search/?q=unilever&kind=quotations", expect.anything());
});

test("nothing found says so", async () => {
  mockApi({ "GET /api/v1/search/?q=zz9": { body: { query: "zz9", groups: [] } } });
  renderSearch();
  fireEvent.change(screen.getByRole("combobox", { name: "Search everything" }), { target: { value: "zz9" } });
  expect(await screen.findByText("Nothing found for “zz9” that you may see.")).toBeInTheDocument();
});
