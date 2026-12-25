import { apiGet } from "./client";
import { can, type Access } from "./access";

/** The panels behind the detail arrows (owner, 25 Dec 2026): more about a customer, supplier,
 * item or ledger account, and the open invoices or bills behind a balance. */
export type DetailKind = "customer" | "customer-balance" | "supplier" | "supplier-balance" | "item" | "account";

/** What an arrow opens: a record by its id, or an item by its code where a page has no id. */
export interface DetailTarget {
  kind: DetailKind;
  id?: number;
  code?: string;
}

export interface OrderRow {
  id: number;
  number: string;
  date: string;
  status: string;
  status_label: string;
  currency: string;
  total: string | null;
  link: string;
}

interface Balance {
  open: string;
  open_count: number;
  overdue: string;
  overdue_count: number;
}

export interface CustomerDetails {
  kind: "customer";
  id: number;
  code: string;
  name: string;
  is_active: boolean;
  phone: string;
  email: string;
  address: string;
  currency: string;
  payment_terms_days: number;
  credit_limit: string | null;
  vat_no: string;
  balance: Balance & { ledger: string };
  open_orders: OrderRow[] | null;
  page: string;
}

export interface CustomerBalanceDetails {
  kind: "customer-balance";
  id: number;
  code: string;
  name: string;
  total: string;
  rows: {
    id: number;
    number: string;
    date: string;
    due_date: string;
    currency: string;
    total: string;
    open: string;
    open_lkr: string;
    days_overdue: number;
    link: string;
  }[];
  page: string;
}

export interface SupplierDetails {
  kind: "supplier";
  id: number;
  code: string;
  name: string;
  is_active: boolean;
  category: string;
  phone: string;
  email: string;
  address: string;
  contact_person: string;
  contact_phone: string;
  currency: string;
  payment_terms_days: number;
  vat_no: string;
  balance: Balance | null;
  open_orders: OrderRow[] | null;
  page: string | null;
}

export interface SupplierBalanceDetails {
  kind: "supplier-balance";
  id: number;
  code: string;
  name: string;
  total: string;
  rows: {
    number: string;
    reference: string;
    date: string;
    due_date: string;
    total: string;
    open: string;
    days_overdue: number;
    link: string;
  }[];
  page: string;
}

export interface ItemDetails {
  kind: "item";
  id: number;
  code: string;
  name: string;
  is_active: boolean;
  description: string;
  category: string;
  unit: string;
  is_stock: boolean;
  stock: { store: string; store_name: string; kind: string; division: string; quantity: string; value: string | null }[] | null;
  stock_total: string | null;
  sees_values: boolean;
  on_order:
    | {
        id: number;
        number: string;
        supplier: string;
        supplier_id: number;
        date: string;
        delivery_date: string | null;
        ordered: string;
        received: string;
        link: string;
      }[]
    | null;
  last_prices:
    | {
        id: number;
        number: string;
        supplier: string;
        supplier_id: number;
        date: string;
        currency: string;
        unit_price: string;
        quantity: string;
        link: string;
      }[]
    | null;
  page: string;
}

export interface AccountDetails {
  kind: "account";
  id: number;
  number: string;
  name: string;
  is_active: boolean;
  type: string;
  description: string;
  includes_sub_accounts: boolean;
  normal: "debit" | "credit";
  balance: string;
  debit: string;
  credit: string;
  recent: {
    entry_id: number;
    number: string;
    date: string;
    description: string;
    account: string | null;
    division: string | null;
    customer: { id: number; name: string } | null;
    supplier: { id: number; name: string } | null;
    debit: string;
    credit: string;
    source_page: string | null;
  }[];
  page: string;
}

export type Details =
  | CustomerDetails
  | CustomerBalanceDetails
  | SupplierDetails
  | SupplierBalanceDetails
  | ItemDetails
  | AccountDetails;

export function detailsPath(target: DetailTarget): string {
  if (target.id === undefined && target.code !== undefined) return `/details/${target.kind}/code/${encodeURIComponent(target.code)}/`;
  return `/details/${target.kind}/${target.id}/`;
}

export const detailsKey = (target: DetailTarget) => ["details", target.kind, target.id ?? `code:${target.code}`];

export const getDetails = (target: DetailTarget) => apiGet<Details>(detailsPath(target));

/** Whether to show an arrow: the same rule the server applies (it checks again on every
 * request, so this only saves the person an arrow that would open "no access"). */
export function canOpen(access: Access | undefined, kind: DetailKind): boolean {
  const any = (...areas: string[]) => areas.some((area) => can(access, area));
  switch (kind) {
    case "customer":
    case "customer-balance":
      return any("sales", "accounting");
    case "supplier":
      return any("payees", "purchasing", "vouchers", "accounting");
    case "supplier-balance":
      return any("vouchers", "accounting") && !access?.kept_from_money;
    case "item":
      return any("stores", "purchasing");
    case "account":
      return any("accounting");
  }
}
