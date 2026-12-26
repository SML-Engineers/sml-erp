# Backlog — Phase 2 (financial accounting)

The full accounting system, so the ERP can replace the company's current accounting system
(spec 6, with the QuickBooks-style features placed in Phase 2 by spec 7A). Payroll follows as
Phase 2b, with its own backlog, once core accounting is live. Same rules as before: work top
to bottom, one task per pull request, and a task is done when every acceptance criterion is a
passing test (or, for pure UI items, checked by the owner).

```
Sales order → Delivery note → Tax invoice → Receipt → Bank deposit → Bank reconciliation
Supplier invoice (Phase 1.6) → Voucher → Payment → Bank reconciliation
Journals, assets, stock, tax, FX → Trial balance → P&L and balance sheet → Month-end and year-end close
```

**Already built, used here:** the chart of accounts and its import, the journal (balanced,
never edited, reversed only), monthly periods closed by the Director, profit and loss per
division, tax components, rates and codes (VAT, SSCL), currencies and dated exchange rates,
company bank accounts and cheque books, payment vouchers and supplier payments with the
Director lock, customers, quotations, proformas, sales orders and customer advances (Phase
1.5), purchase orders, GRNs, QC, stock at weighted average cost, supplier invoices with
three-way match, debit notes and advances to suppliers (Phase 1.6), the approval engine,
number series, document email and the audit log.

**How it goes live (spec 8.2):** migration of the opening balances, one month in parallel with
the current system, then the current system stops. Until then Phases 1, 1.5 and 1.6 run
alongside it.

Status: `[ ]` to do · `[x]` done

---

## A. The ledger

- [x] **P2-01 Manual journal entries with approval** (spec 6, 4.6)
  The Accountant enters a journal (date, narration, lines with account, division, debit,
  credit; scans attached); it is numbered, and posted only when approved. Nobody approves
  their own journal. A line that debits a supplier's payable and credits a bank or cash
  account is refused (spec 4.6: suppliers are paid only through vouchers). Posted journals
  are reversed, never changed. Journals list with Excel and PDF.
  - Done: Accounts → Manual journals. Numbered MJ{YY}{MM}{DD}{XX}; the Director approves
    every journal for now (question 3 still open; the approval matrix can add an amount
    limit later); returned journals go back to draft, rejected ones stay rejected. Approval
    posts the entry (JV…), so a month closed meanwhile refuses it. Income and expense lines
    need a division, payables lines need the supplier, and accounts receivable is not
    offered (customer balances change only through sales documents). The payment lock is
    also a database rule on every journal entry that is not a supplier payment. Once sent,
    a journal, its lines and files never change (database guard); only drafts are deleted.
  - Owner, 16 Nov 2026: **clear statuses.** "Draft of Nimal", "Waiting for Ruwan
    (Director)", "Returned by Ruwan", "Approved by Ruwan", "Rejected by Ruwan". Recurring
    journals already show their next date or "Stopped", so they stay as they are.

- [x] **P2-02 Recurring journals**
  A template (lines, amounts, every month or quarter, start and end) makes a draft journal on
  its date, which then follows P2-01's approval. Accruals can be set to reverse on the first
  day of the next month.
  - Done: Accounts → Recurring journals. The Accountant keeps templates (every month, quarter
    or year, on a day 1–28 or the last day, from a start date to an optional end date). Each
    morning (00:40) a due template makes a numbered draft for its owner, who is notified and
    sends it for approval as usual; days the job missed are caught up, a closed month is
    skipped with a notice, and a template stops after its end date. Any manual journal can be
    marked as an accrual: once approved, it is reversed automatically (00:45) on the first day
    of the next month, or today if that month has been closed meanwhile. Template changes
    affect only journals still to be made; a journal's template link never changes.

- [x] **P2-03 Trial balance, general ledger and balance sheet** (spec 6, reports)
  Trial balance for any date, general ledger detail per account for a period, balance sheet,
  each for the company or one division, with comparison columns (previous month, previous
  year). Every figure opens the transactions behind it, down to the document and its scans
  (spec 7A). Excel and PDF.
  - Done: Accounts → Financial reports, with four tabs: trial balance, balance sheet, profit
    and loss (the P0-16 report, now on screen and in Excel/PDF) and general ledger. Any date,
    the company or one division, sub-accounts shown or rolled into their parent, comparison
    with the end of the previous month or the same day last year. Every figure opens the
    ledger behind it; every ledger line opens its journal entry and the document (with its
    scans) that posted it: manual journal, opening stock, GRN, supplier invoice, debit note,
    customer advance, or the voucher of a supplier payment. Merged accounts show under the
    account that replaced them. Until the year-end close (P2-23), the profit to date is shown
    inside equity, so the balance sheet balances; a division's balance sheet shows bank, loans
    and capital as "funded at company level".
  - Testing T39 (21 Nov 2026): the journal entry a document was posted as opens from it:
    "posted as JV…" on supplier invoices and returns, payments (saved message, list,
    cancellation reversal), receipts, payroll, stock work, stock movements, cheques, assets,
    job transfers and the QuickBooks opening balances (`components/JournalLink.tsx`). It
    goes to Accounts → Journal, which opens that entry; people who cannot open the journal
    see the number only.

## B. Sales invoicing and receivables

- [x] **P2-04 Delivery notes** (spec 5.3, 6)
  From an open sales order, the delivery of what leaves the factory: quantities per line
  against the order's deliveries, vehicle, received by; printed for the customer to sign. The
  order becomes Partly delivered, then Delivered. (Finished-goods stock: see question 4.)
  - Done: Sales → Delivery notes (also open to the Store Supervisor). Numbered
    DN{YY}{MM}{DD}{XX}; made from an open order with the quantity of each line delivered
    now, vehicle, driver and delivery address; issued when the goods leave, which moves the
    order to Partly delivered or Delivered (a new order status). Never more than is still to
    deliver (also a database rule, checked again at issue). Printed without prices, with a box
    for the customer's name, signature, date and stamp; the signed copy (scan), who received
    it and when are recorded when it comes back. An issued note never changes; the Sales
    Manager or the stores cancel it with a reason and its quantities are open again. An order
    with delivery notes is completed, not cancelled. No finished-goods stock (question 4).
  - Owner, 16 Nov 2026: **clear statuses.** "Draft of Dilini", "Issued by Kamal, not signed
    yet", "Signed by Sunil Fernando" (the customer's person, in full), with ", invoiced" once
    on an issued tax invoice, and "Cancelled by Kamal".

- [x] **P2-05 Tax invoices** (spec 6.1)
  From delivered quantities: the Inland Revenue format exactly (Gazette 2481/22), numbered
  YYMMM_QQQQ_XXXXX per division, SSCL then VAT on (subtotal + SSCL), amount in words. Issuing
  posts Dr Accounts receivable, Cr Sales (per division), SSCL and VAT payable. Never edited or
  deleted once issued; refused for a division without its tax-invoice code. PDF and email.
  - Done: Sales → Tax invoices. A draft is prepared by Sales or the Accountant from an
    order's delivery notes not yet invoiced (each delivery line is invoiced once, a database
    rule); prices, discount and tax codes come from the order, taxes at the invoice date's
    rates. The Director, the Accountant or a salesperson given the "Issue tax invoices" right
    issues it (owner, 3 Nov 2026): only then is it
    numbered (YYMMM_IC_XX, monthly per division, so drafts leave no gaps), the supplier's and
    customer's details copied onto it, and Dr Accounts receivable (with the customer, a new
    field on ledger lines), Cr the division's sales account (Accounts → Sales accounts:
    goods and tooling), Cr SSCL and VAT payable posted. Needs the division's tax invoice code
    and the company's TIN. Printed as in spec 6.1 (dates MM/DD/YYYY, amount in words,
    Customer / Prepared By / Checked By), emailed with the PDF. Issued invoices, their lines
    and taxes never change (database guard); an invoiced delivery note cannot be cancelled.
    A delivered order is Completed once fully invoiced. LKR only until P2-09.
  - Owner, 16 Nov 2026: **clear statuses.** "Draft of Dilini"; an issued invoice says how far
    it is settled: "Issued, not paid", "Partly paid", "Paid", "Paid, receipt waiting for
    approval" or "Credited in full" (approved credit notes, receipts and advances set off).

- [x] **P2-06 Credit notes**
  Against an issued invoice (returned goods, price correction), with a reason and the
  approval the owner chooses (question 3); posts the reverse of the invoice's lines, never more
  than what was invoiced.
  - Done: Sales → Credit notes, made from an issued invoice by Sales or the Accountant: kind
    (goods returned, price correction, other) and reason required; each line credits an
    amount before tax (and the quantity for returned goods), never more than is left after
    approved notes (database rule, checked again at approval); taxes at the invoice's rates.
    Approved through the approval engine by the Director, or by a person the Admin gives the
    "Approve credit notes" right to, confirmed by the Director (owner, 3 Nov 2026); the engine
    now lets a document type name such a right. Approval numbers it CN{YY}{MM}{DD}{XX} and
    posts Dr Sales, Dr SSCL and VAT payable, Cr Accounts receivable (the customer). Printed;
    approved and rejected notes never change. Returned goods go back into no stock until
    Phase 3.
  - Owner, 16 Nov 2026: **clear statuses.** "Draft of Dilini", "Waiting for Ruwan
    (Director)", "Returned by Ruwan", "Approved by Ruwan", "Rejected by Ruwan".

- [x] **P2-07 Customer receipts and allocation**
  The Cashier records money in (cheque, transfer, cash, card, QR), allocated to one or more
  invoices; advances (Phase 1.5) set off against the invoice of their order. Cheques received
  go to Undeposited funds until deposited (P2-14); post-dated cheques wait for their date.
  - Done: Vouchers and payments → Customer receipts. The Cashier records the money (how, the
    reference, the date) and splits it over the customer's issued invoices, with a "fill
    oldest first" button; the split must add up to the amount and no invoice gets more than
    is open on it (total less approved credit notes, other receipts not rejected and advances
    set off; also a database rule). Numbered from the RC series shared with advances. The
    Accountant approves (question 12, default); approval posts Dr the bank or cash account
    (Undeposited funds for a cheque), Cr Accounts receivable with the customer per invoice. A
    post-dated cheque is approved but posted by a daily job on its date; cheques more than six
    months ahead or old are refused. Rejecting posts nothing and frees the invoices. Printed
    receipt listing the invoices paid. Issuing a tax invoice now sets off the approved
    advances of its order (or of the order's proforma or quotation), oldest first, up to the
    invoice total: Dr Customer advances, Cr Accounts receivable; the Accountant can also set
    off any approved advance of the customer by hand, from the advance's page. The invoice page
    shows what was received, waiting, set off and still open. LKR only until P2-09.
  - Owner, 17 Nov 2026: on the advance's page, when the customer has no tax invoice to set
    off yet, it says so ("No tax invoices of this customer to set off yet") instead of an
    empty box; when there are invoices, the list is full width and clear of the history.
  - Owner, 16 Nov 2026: **clear statuses.** Receipts say "Waiting for Nimal (Accountant)",
    "Approved by Nimal", "Approved by Nimal, cheque not yet due", "Rejected by Nimal" or
    "Cheque returned"; advances say who they wait for and who approved or rejected them, then
    "Partly set off" or "Set off in full".

- [x] **P2-08 Customer statements, aging and credit limits** (spec 6, 7A)
  Statements (PDF, email), receivables aging (current, 30, 60, 90, over 90 days), credit limit
  and payment terms per customer checked on new sales orders and invoices (question 5).
  Automatic reminders per customer on a schedule from the finance mailbox, stopping when paid;
  each reminder is recorded.
  - Done: Sales → Receivables and statements. The aging shows per customer what is open on
    its invoices at a date (not yet due, 1-30, 31-60, 61-90, over 90 days past the due date;
    approved receipts only), next to its receivables ledger balance, with Excel and PDF. The
    statement is the customer's receivables ledger for a period (opening balance, every
    posting with a running balance, closing balance) with its open invoices by age, advances
    held and credit status; printed, Excel, and emailed by the Accountant from the finance
    mailbox. Credit control (question 5, block): confirming a sales order or issuing a tax
    invoice is refused when the customer has an overdue invoice or would go over its credit
    limit (open invoices less receipts recorded and advances held, plus the new document; no
    limit when empty). The document goes on Sales → Credit holds, the Director is notified
    and allows that one document with a note ("Allow documents on credit hold", Director's
    role; sensitive); the allowance covers it up to that amount. Holds are never deleted and
    allowed ones never change (database). Reminders: the Accountant switches them on per
    customer with how often (1-90 days); a daily job (Monday to Saturday, 08:15) emails the
    statement while invoices are overdue, in the name of the person who switched them on, and
    stops once paid; each is recorded (insert-only).

- [x] **P2-09 Export invoices and exchange differences** (spec 5.5, 6)
  Tax invoices in the customer's currency at the day's rate; the receipt at its own rate posts
  the realised exchange gain or loss. Export VAT treatment as the tax advisor confirms.
  - Done: a tax invoice is in its sales order's currency, at the rate of the invoice date (the
    latest on or before it; no rate, no invoice), printed with the currency, the rate and the
    LKR total. The ledger carries LKR: each sales account and tax converted, the receivable
    their sum. Receipts are in the invoices' currency (one currency per receipt, into an
    account of that currency; also a database rule) at the receipt date's rate: Dr bank at
    that rate, Cr receivable at the invoice's rate, the difference to Exchange gain or
    Exchange loss per division. The last payment of an invoice takes off exactly what is left
    in LKR, so no cents stay behind. Advances are set off only against invoices of their
    currency: Dr Customer advances at the advance's rate, Cr receivable at the invoice's,
    difference to exchange gain or loss. Credit notes reverse at the invoice's rate. Aging,
    statements and credit control count each invoice in LKR at its rate. Existing records
    were all LKR (rate 1). VAT treatment of exports follows the tax code on the lines
    (question 14). Month-end revaluation of what is still open is P2-21.

## C. Payables, completed

- [x] **P2-10 Supplier statements and payables aging**
  Payables aging per supplier and division; the supplier's statement typed or imported and
  reconciled with our ledger, differences listed.
  - Done: Vouchers -> Payables and supplier statements. What we owe each supplier comes from
    our documents, so it covers both ways suppliers are paid: matched supplier invoices (LKR
    total less advances set off, debit notes and the paid part of their vouchers) and invoices
    on vouchers (each line less the paid part of its voucher; payments pay a voucher's lines in
    proportion, as the ledger books them). Advances before goods are not payables. Aged by
    days past the due date (the invoice's, or the voucher line's invoice date plus the
    supplier's terms), at any date, per division, with Excel and PDF; a supplier opens its
    items. Supplier statements: typed in or imported from Excel or CSV (heading row with
    Date, Reference, Description, Debit, Credit found anywhere in the first 30 rows; totals
    and balance lines skipped), then matched to our invoices, debit notes and payments of the
    period by reference (letters and digits only; "Chq 000100" matches cheque 000100) and
    payments without one by amount within a week. The page lists what agrees, what is only on
    theirs, what is only in ours, and their closing balance against what we owe. The
    Accountant marks it checked with a note; it then never changes (database). Suppliers in
    another currency are compared for invoices only until foreign payments (P2-11).

- [x] **P2-11 Payment follow-ups: spoiled cheques, cancelled payments, foreign currency**
  (known gaps from Phase 1) A payment is cancelled with a reason and the Director's approval:
  a reversing entry, the cheque leaf marked spoiled, the voucher open to pay again. Payments in
  the supplier's currency at the day's rate, with the realised exchange difference.
  - Done: on the voucher page the Cashier or the Accountant asks to cancel a payment, with the
    reason; the Director approves through the approval engine ("payment_cancellation", one
    request at a time; nobody approves their own). Approval posts the reversing entry (dated
    like the payment when its month is open, otherwise today), marks the payment cancelled and
    its cheque leaf spoiled (the number is never used again), and opens the voucher to pay
    again (approved, or partly paid). Refused when the voucher paid an advance already set off.
    The database still keeps payments and cheque leaves insert-only, except exactly these
    changes with an approved request, and a paid voucher locked except when a cancelled
    payment leaves part of it unpaid. Foreign currency: a voucher whose lines all pay supplier
    invoices in one foreign currency may be paid from an account in that currency, at the
    payment date's rate; the payment covers the voucher in proportion (the last one exactly
    what is left) and the difference between the bank's LKR and the invoices' rate is posted
    to Exchange gain or Exchange loss. Payments keep their currency, the amount that left the
    account and the rate; supplier statements now compare payments in the statement's
    currency.
  - Owner, 17 Nov 2026: on the voucher page each payment row has its own **Cancel…** button
    that opens its reason box ("Why cancel it", then Ask the Director, or Cancel to close);
    the reason boxes are no longer all open under the table.
  - Owner, 17 Nov 2026: the "Payment saved" message shows the cheque number in bold ("Cheque
    no. 100002. Write this number on the cheque."), or the reference for other methods.
  - Owner, 16 Nov 2026: **clear statuses.** The Payments made list has a Status column:
    "Paid", "Cancellation waiting for Ruwan (Director)", "Cancelled, approved by Ruwan" or
    "Paid (cancellation refused by Ruwan)"; the voucher page names who a cancellation waits for.

- [x] **P2-12 Withholding tax on payments** (spec 6, tax)
  Where the law requires it (question 6): WHT worked out on the voucher, the supplier paid the
  net, WHT payable credited, and a WHT certificate printed for the supplier.
  - Done: built switched off (owner, 3 Nov 2026). A withholding tax can be chosen only once it
    has a confirmed rate; the "WHT" tax has none, so nothing changes until the Accountant enters
    a rate under Settings → Tax rates. Then, when coding a voucher, the Accountant picks WHT per
    line (not on an advance line); it is the rate on the invoice date times the amount before
    VAT, rounded half-up, kept on the line with its rate (rule 11). The voucher shows the WHT
    kept and the amount payable; the Director approves both, and the database freezes them.
    The Cashier enters what the payee receives: the payment settles the matching share of the
    voucher, credits the bank with what was paid and the WHT payable account (2120) with the
    rest, and numbers a WHT certificate (WHT{YY}{MM}{NNNN}) with the supplier's name and TIN,
    gross, rate, tax kept and amount paid, printable as a PDF. The last payment keeps exactly
    the WHT left; a cancelled payment gives its WHT back to keep again. A voucher with WHT is
    paid in LKR. Supplier statement matching lists the WHT kept as its own credit, with the
    certificate number. Defaults you can change: WHT is on the amount before VAT; the payment
    date sets the certificate month.

- [x] **P2-13 Purchase requests and reorder alerts** (spec 6, 7A)
  A reorder level and quantity per item and store; falling below it notifies the stores
  person and purchasing, with a one-click purchase request to the usual supplier. Requests
  are approved, then become a draft PO.
  - Done: Purchasing → Reorder levels. The stores person or purchasing sets a level and a
    reorder quantity per stock item and main store, with the usual supplier (or, if none, the
    supplier of the item's last order). Every hour (and when a level is saved) the stock in
    the store plus what is coming (open purchase orders of the division and requests not yet
    ordered) is compared with the level; at or below it, the stores person and purchasing of
    that division are told once (bell and email, "reorder_alert"), and again only after the
    stock has gone back above. One click raises a draft purchase request (PR{YY}{MM}{NNNN})
    for the reorder quantity from the usual supplier; requests can also be typed in. Its
    author sends it; it is approved through the approval engine, never by its author, and can
    be returned or rejected. Purchasing then makes an approved request into a draft purchase
    order, at the last price paid to that supplier unless a price is typed; the order goes to
    the Director as usual. The database keeps a request's lines once it is sent and never
    changes a rejected, cancelled or ordered one. Defaults you can change: the Director
    approves requests (Settings → Approvals can give it to another role); "at or below" the
    level raises the alert; the check runs hourly.
  - Owner, 18 Nov 2026: the "New purchase request" form shows only to those who may raise
    requests (stores or purchasing, enter); someone who can only view sees the list. Each
    line's item box takes the full width, with the quantity beside it.
  - Owner, 16 Nov 2026: **clear statuses.** "Draft of Kamal", "Waiting for Ruwan
    (Director)", "Returned by Ruwan", "Approved by Ruwan", "Rejected by Ruwan".

## D. Banking and cash

- [x] **P2-14 Cheque register, deposits and transfers**
  Cheques issued and received in one register (status: issued, presented, cleared,
  returned, spoiled); deposit slips from Undeposited funds; returned cheques reverse the
  receipt; transfers between the company's own accounts, approved like vouchers.
  - Done: Accounts → Cheque register (Cashier or Accountant). Customers' cheques: awaiting
    approval, post-dated, in hand (posted to Undeposited funds), deposited, cleared, returned.
    A deposit slip (DP{YY}{MM}{NNNN}) takes cheques in hand, dated on or before the deposit
    day, to an LKR bank account: Dr the bank, Cr Undeposited funds. A returned cheque needs
    the bank's reason: the receipt's entry is posted in reverse, crediting the bank it was
    deposited in (or Undeposited funds if it never was), the receipt becomes "Cheque returned"
    and its invoices are open again (also in the database's open-amount check and in the
    aging at any date). A cleared cheque is not returned. Our cheques: issued, cleared,
    spoiled (cancelled payments, P2-11), each with its payment and payee. "Presented" is not
    kept separately: the bank shows a cheque only once it is paid, so it goes from issued to
    cleared (by hand now; from the bank statement with P2-16). Deposits, deposit lines and
    clearances are insert-only. Transfers between our own accounts were already Internal
    Transfer vouchers (Clerk → Accountant → Director, paid by the Cashier); nothing new was
    needed. Defaults you can change: no approval for deposits or returned cheques (the
    Cashier or the Accountant records them, with the audit log); bank charges on a returned
    cheque are a separate journal; advances paid by cheque still go straight to the bank
    account chosen.

- [x] **P2-15 Bank statement import** (spec 7A)
  Statement files (CSV or Excel) read with a template per bank: Commercial Bank, Sampath,
  Seylan, People's Bank, Bank of Ceylon and HNB first, each checked against a real export
  (the owner supplies one per bank); then the other nine.
  - Received (2 Nov 2026): a Commercial Bank statement as a PDF with real text (JasperReports),
    columns date, description, debit, credit, balance with Cr/Dr. Kept outside the
    repository (it holds account data). Excel/CSV exports asked for as well. The Accountant can correct a
  template or add a bank without a code change.
  - Done: Accounts → Bank statements (Accountant). A template per bank says how its file is
    laid out: for Excel or CSV the column headings (date, description, reference, money out
    and in, or one signed amount, balance) and the date format; for a PDF with text, each line
    starting with a date is a transaction, its last amounts are money out/in and the balance
    with Cr/Dr, and lines without a date continue the description. With only one amount the
    direction comes from the balance. The file is read and shown first; every balance must
    follow from the one before (from the "Balance B/F" line, the opening balance typed, or the
    last statement's closing balance), so a misread file is refused. The same file is
    imported once per account; lines already imported from an overlapping statement are
    skipped. Imported lines never change (database guard); a wrong import is deleted whole.
    The Accountant adds or corrects templates on the same page, with no code change. Loaded:
    "COMBANK-PDF", built from the layout notes of 2 Nov 2026 and marked "not yet checked"
    until a real file imports correctly (the PDF itself is not kept). New library: pypdf, to
    read PDF text. The other banks' templates are added when their exports arrive.
  - Owner, 9 Nov 2026: the banks give statements **only as PDF**; PDF reading (as built) is
    agreed. Next step: the Accountant imports a real Commercial Bank statement on the owner's
    PC to confirm "COMBANK-PDF"; each other bank's template is added (on the page, or by us
    from a redacted sample kept outside the repository) when its statement arrives.

- [x] **P2-16 Bank reconciliation** (spec 6, 7A)
  Imported lines matched to payments, receipts, deposits and transfers (amount, date, cheque
  number, reference); suggestions for the rest from rules and earlier coding; bank charges and
  interest added with one click. Nothing posts without the Accountant's click. The month's
  reconciliation is locked when done.
  - Done: Accounts → Bank reconciliation (Accountant). Each statement line is matched to the
    journal entry that moved the same money through the bank account (supplier payment,
    deposit slip, receipt or advance into the bank, internal transfer, journal): same amount
    and direction, from 90 days before to 10 days after the line. The suggestion is the only
    such entry, or the one whose cheque number, deposit or transfer reference appears on the
    line; "Accept all suggestions" matches them in one click, and any line can be matched by
    hand or undone. A line with nothing in the books (charges, interest) is posted from the
    line in one click (Dr/Cr the account and the bank, dated like the line) to the account a
    rule gives ("description contains...", kept on the same page) or that the same line went
    to before, or one chosen. The page shows the balance per bank and per books, the book
    items not yet on the statement, the lines not yet in the books, and the difference. A
    month (ending on its last day) is finished only when every line to its end is in the
    books and the difference is nil; it is then locked (database guard: its matches and
    statement lines no longer change) and its matched cheques and deposits are marked cleared
    on the statement date. Defaults you can change: the 90/10-day window; every bank line
    must be in the books before the month is finished; book items dated before the first
    imported statement are taken as already reconciled.

- [x] **P2-17 Petty cash** (spec 6)
  An imprest float per custodian; small expenses recorded with their slips; replenishment
  through a petty cash voucher that follows the normal three approvals.
  - Done: Accounts → Petty cash. A petty cash account (custodian and float, already in Bank
    and cash accounts) is kept the imprest way. The custodian records each expense with a
    photo or PDF of its slip (who was paid, what for, how much, and the account if known),
    numbered PE{YY}{MM}{NNNN}; nothing is posted then, and what is spent and not yet paid back
    can never be more than the float. The Clerk makes a draft Petty Cash voucher from the
    expenses waiting, one line per expense with its slip attached and its account filled in;
    it follows the three approvals, and paying it (in cash) posts the expenses and makes the
    float whole. A rejected, deleted or cancelled voucher frees its expenses for the next
    one. Once on a voucher, an expense never changes and is never deleted (database guard).
    Default you can change: the custodian (or the Accountant) records expenses; the Clerk
    makes the voucher, payable to the custodian as a payee.

## E. Stock and fixed assets

- [x] **P2-18 Stock issues, adjustments and stock count** (spec 6, inventory valuation)
  Material issued to a division or section (later to a job or production order, Phase 3) and
  returned to stores, at weighted average cost; adjustments and write-offs with a reason and
  the Director's approval; a stock count sheet, counted quantities entered, differences
  approved and posted. The same count loads opening stock (question 7). Finished goods and WIP
  accounts are set up for Phase 3.
  - Done: Purchasing → Stores work (stores person; the Accountant sees it). Issues
    (MI{YY}{MM}{NNNN}) from a main store to a division or section take the oldest lot first
    unless one is chosen, at the weighted average cost (the last of an item takes exactly the
    value left), posted at once: Dr the item's expense account (Raw materials used, 5010, if
    it has none), Cr its inventory account. Unused material comes back against its issue,
    into the same lot, at the cost it went out at, never more than went out. Adjustments
    (found or lost) and write-offs (out only) need a reason and lot per line and move nothing
    until the Director approves (never their author): then Dr/Cr inventory against the new
    Stock adjustments and write-offs (5070); stock found of an item never held needs its
    cost typed. A stock count lists what the books hold per item and lot on the day; the
    counts are typed in (0 for what is missing, new lines for what is found); submitting
    sends the differences to the Director as an adjustment, or closes it as agreed. Issues
    never change; adjustments only as drafts; count sheets only while counting (database
    guards). Opening stock keeps its own count sheet (P16-15). Work in progress (1220) and
    Finished goods (1230) are now system accounts, ready for Phase 3.

- [x] **P2-19 Fixed asset register and depreciation** (spec 6)
  Assets (machines, moulds, vehicles, buildings, equipment) with cost, date, division, method
  and rate per class (question 8); monthly depreciation posted after the Accountant checks
  it; disposals with the gain or loss; moulds carry their shot count, filled from production
  in Phase 3.
  - Done: Accounts → Fixed assets (Accountant), a new "assets" app. Classes loaded from the
    list proposed on 3 Nov: land, buildings, plant and machinery, moulds and tooling, motor
    vehicles, furniture and fittings, office and computer equipment, with their accounts from
    the starter chart (cost 1500–1560, accumulated depreciation 1590, depreciation 6800, gain
    7030, loss 8020). Methods and rates are dated per class (rule 11) and entered by the
    Accountant as the auditors agree; until then a class is not depreciated (a month with
    such assets is refused, naming the class); land never is. Assets (FA{NNNN}) carry class,
    division, machine, purchase date and cost, first month, residual value, depreciation
    already charged (for the go-live register) and the mould shot count. A month is worked out
    (straight line on cost less residual, or reducing balance on book value, a twelfth of the
    yearly rate, never below the residual), checked as a draft, then posted in order: Dr
    depreciation, Cr accumulated depreciation per class and division. A disposal needs the
    months before it posted, and posts the cost out, the depreciation back, the money
    received and the gain or loss; the asset is not depreciated in the month it goes. Posted
    months, used rates, depreciated assets' cost and dates, and disposed assets never change
    (database guards).
  - Change (owner, 8 Nov 2026): each class has default terms, all straight line: buildings 5%
    / 20 years, plant and machinery 10% / 10 years (corrected by the owner the same day), moulds
    and tooling the same as plant and machinery (our choice), motor vehicles 20% / 5, furniture
    and fittings 25% / 4, office and computer equipment 25% / 4; land none (furniture and computers
    amended by the owner on 9 Nov 2026 to 20% / 5 years, PR #183). Every asset has its
    own dated terms (method, rate, useful life), taken from its class unless the Accountant
    enters different ones with a reason, and the **Director approves each asset's terms**
    (Accounts → Fixed assets → Waiting for the Director) before it is depreciated; a month with
    an asset without approved terms is refused, naming it. A change to a class's defaults also
    needs the Director and applies only to assets registered after it. Assets registered
    before are sent in one go with their class's defaults. For straight line the rate is
    100 ÷ the life; either may be entered. New terms start after the last posted month; approved
    or rejected terms never change (database). Defaults used for the 8 Nov questions 2, 3 and 5.

## F. Tax, currencies, budgets and closing

- [x] **P2-20 Tax reports** (spec 6)
  VAT return (output and input tax, by month), SSCL and WHT reports in the layouts the filings
  need, each traced to the invoices behind it. Rates stay dated master data.
  - Done: Accounts → Tax reports (Accountant; Financial reports view too), by month, on screen
    and as Excel or PDF. VAT return: supplies from issued tax invoices less approved credit
    notes, by the tax code on each line, in LKR at each invoice's rate: standard-rated,
    zero-rated (ZERO-RATED: exports, shown apart as decided on 3 Nov), exempt, outside VAT;
    output VAT as charged, checked against the VAT payable account (a difference is shown);
    input VAT as claimed in the books (every posting to VAT receivable: supplier invoices and
    the recoverable VAT of paid vouchers), each with its document and supplier; VAT payable =
    output − input. SSCL: the levy on each invoice less credit notes, with its rate and base.
    WHT: tax kept from supplier payments, with the certificate, supplier and TIN, rate, gross,
    tax and amount paid. Every line links to its document. The layouts follow the return's
    boxes; the tax advisor confirms them before the first filing.

- [x] **P2-21 Month-end revaluation** (spec 5.5, 6)
  Open foreign-currency receivables, payables and bank balances revalued at the month-end rate;
  the unrealised difference posted and reversed on the first day of the next month.
  - Done: Accounts → Month-end revaluation (Accountant). A month is worked out as a draft at
    the month-end rate (the latest on or before the last day): issued customer tax invoices and
    posted supplier invoices in a foreign currency with something open (what is left in the
    currency, what the books carry in LKR at the invoice's rate, the value at the month-end
    rate, the difference), and the foreign-currency bank and cash accounts (their balance in
    the currency from the month's imported statement, or typed by the Accountant, against the
    ledger's LKR balance). Advances are not revalued (IAS 21: settled in goods, not money).
    Posted, the invoices' differences go to the receivable or payable (with the customer or
    supplier, per division) against a new system account, Unrealised exchange gain or loss
    (8020), dated the last day, and are reversed on the first day of the next month, so later
    receipts and payments still work out the realised difference from the invoice's rate.
    Default (owner may change): bank and cash differences go to Exchange gain or Exchange loss
    and are not reversed, so the books carry the money held at the latest rate; reversing them
    would leave old differences on the bank account forever. A posted month never changes
    (database); no Director approval, like depreciation.

- [x] **P2-22 Budgets** (spec 6)
  Budgets by account, division and month (typed or imported from Excel), approved by the
  Director; budget against actual in the P&L, with the difference and %.
  - Done: Accounts → Budgets. A budget is a financial year (from the start month in Settings →
    Organisation, April by default) of amounts per income or cost account, division and month,
    in LKR, income and costs both typed as positive. The Accountant prepares it on the page
    (a grid with a column per month) or imports it from Excel in the layout of its own
    download (Account number or name, Division, then month columns such as "Apr 2027"; rows
    with no amounts skipped; all or nothing, every wrong row listed), then sends it to the
    Director ("budget" approval type, seeded with a 2-day reminder; never approved by the
    person who prepared it), who approves, returns or rejects it. An approved budget never
    changes: a revision is a new version of the year that starts as a copy and replaces the
    approved one once approved; one version of a year is open at a time; rejected and replaced
    ones are kept (database). The profit and loss (company or a division, any dates) shows the
    approved budget for the months of the period beside each account, the difference (actual
    less budget, positive is better: more income or lower costs) and the difference as a % of
    the budget, also in Excel and PDF. Overhead allocation (spec 3.4) is not in the budget.

- [x] **P2-23 Month-end and year-end close**
  A month-end checklist (reconciliations, depreciation, revaluation, accruals) before the
  Director closes the month; the year-end close carries the year's profit to retained earnings
  and opens the next year. Reopening needs the Director and a reason.
  - Done: Accounts → Month-end and year-end close. The month's checklist: every active bank
    account reconciled to the month end; depreciation posted (when an asset is depreciated in
    the month); the revaluation posted (when anything is held in a foreign currency); no manual
    journal of the month left as a draft or waiting; accruals and prepayments entered. The
    system checks the first four itself; the Accountant marks any item done with a note (the
    accruals always, the others when done another way or not needed that month); notes are
    never changed (database). The Director's Close button (here and on Accounting periods) is
    refused until every item is done. Year end: once all twelve months of a financial year are
    closed, the Director closes the year: one entry on the first day of the next year moves
    every income and cost account's balance, per division, to Retained earnings, so the new
    year starts from nil; the profit and loss report leaves that entry (and any reversal) out,
    so the closed year's report does not change. Reopening the year (Director, reason)
    reverses the entry and is recorded; a month of a closed year can be reopened only after
    the year is. A year-end close is never deleted or changed otherwise (database).

## G. Reports and dashboards

- [x] **P2-24 Cash flow statement and financial dashboard** (spec 6, 7A)
  Cash flow statement (indirect method). Home page tiles for P&L, cash, receivables and
  payables, per division or for the company; every tile opens the report behind it.
  - Done: Financial reports → Cash flow, for any period, on screen, Excel and PDF. It starts
    from the period's profit, adds back depreciation (the asset classes' accumulated
    depreciation accounts) and explains the rest of the change in cash (Bank-type accounts:
    bank, cash, petty cash) by the change in each balance sheet account, by its type:
    operating (receivables, other current assets, payables, credit cards, other current
    liabilities), investing (fixed assets, other assets), financing (long-term liabilities,
    equity). It always adds up to the actual change in cash; a difference would be shown. The
    year-end closing entry is left out. Each account line opens its ledger. For the company
    only (money moves between divisions through shared accounts). Home page (Financial
    reports: View): profit this month (income, costs), profit of the financial year so far
    with the approved budget so far, cash and bank (company, or the accounts set up for a
    division), what customers owe us and what we owe suppliers with the overdue part; for the
    company or a division; each tile opens its report.

- [x] **P2-25 Cash flow planner** (spec 7A)
  Bank balances projected day by day for 13 weeks from approved unpaid vouchers, invoices due
  (by each customer's payment history) and recurring payments; "what-if" items change the
  projection but are never posted.
  - Done: Accounts → Cash flow planner (Financial reports: View; company only). Starts from
    today's balance of the bank, cash and petty cash accounts and projects it day by day for
    13 weeks (by week on the page, with a chart, the lowest point and a warning if it goes
    below nil). Money in: what customers owe on issued invoices, on the due date moved by the
    customer's average days late over the last year (weighted by amount, never early), or
    today if that has passed; post-dated cheques on their date and cheques not yet banked
    today (their invoices not counted twice). Money out: what we owe suppliers (supplier
    invoices and unpaid voucher lines, as in the payables aging) on the due date or today if
    overdue; recurring journals that move money in or out of a bank or cash account, on each
    date of their schedule. "What-if" items (description, date, amount in or out) are added
    and removed by the Accountant, can be switched off on the page, and are never posted.
    Each week opens its items, each linked to its document. Payroll is added in Phase 2b.

- [x] **P2-26 Custom report builder** (spec 7A)
  From a standard report or a data source: columns, filters, grouping, subtotals and period
  columns; saved, shared with a role, exported and emailed. A user sees only what their role
  and divisions allow.
  - Done: Report builder (main menu, for everyone; each source checks its own area). Data
    sources: journal lines (Financial reports), payment vouchers (Vouchers: as on the voucher
    pages), customer tax invoices (Sales), supplier invoices (Vouchers) and stock movements
    (Stores), each limited to the person's divisions. Five ready-made reports to start from
    (sales and purchases by month, costs by account and division, vouchers by payee, stock
    value by item). Columns chosen and put in order by drag-and-drop (arrows on a phone);
    filters (text is/contains, dates and amounts from/to/is); one grouping with subtotals and
    a total; sort; period columns spreading one amount over months or divisions. At most
    5,000 rows (the page says so). Saved by name, private or shared with a role (only the
    owner changes or deletes it; whoever runs it sees only what they may); Excel and PDF;
    emailed with the "report" message of Settings → Document email and the Excel attached.
    Production data is added as a source in Phase 3.
  - Owner, 13 Nov 2026 (from his testing, A8): each column's tick box now sits on the same line
    as its name (they showed a line above, looking misplaced), and counts show with thousands
    separators (3,960, not 3960).

- [x] **P2-26b Report builder, part 2** (spec 7A; owner, 25 Dec 2026)
  The owner chose "more data and monthly emails": the documents the builder could not yet
  report on, moving dates so a saved report never needs new dates, and saved reports emailed
  by themselves.
  - Done: eight new sources: quotations (Sales), sales order lines with delivered and still
    to deliver (Sales), delivery note lines (Sales or Stores), customer receipts (Supplier
    payments and receipts; division of the first invoice paid), purchase order lines with
    received and still to come (Purchasing), GRN lines (Stores), incoming inspections
    (Quality) and the fixed asset register with depreciation to date and book value
    (Accounting), each read through its module's own visibility. Date filters "is in" and
    "up to the end of" a moving period (today … last financial year), worked out on the day
    the report runs and named with their dates in the PDF heading and the email subject; a
    text filter "is not". "Totals only": one line per name, code or date, added up by the
    database (no 5,000-row limit on what is added). Six ready-made reports: stock on hand by
    item and store today, sales orders still to deliver by customer, purchase orders still to
    come by supplier, quotations last month by salesperson, money received this month by
    customer, fixed asset register by class.
  - Emailed by itself: the owner of a saved report picks every day, every week (weekday) or
    every month (day 1 to 28) and the people, from active users with an email (at most 20).
    Sent at 6:30 each morning from the document mailbox with the "report" message and the
    Excel file, once per day at most; each person gets the report run with their own access
    and divisions, and anyone who may not see its data is left out, with the reason shown to
    the owner under the form. Nothing is sent, or marked sent, while the mailbox is not set
    up. Every email is kept in the insert-only record of emails sent.

- [x] **P2-26c Accountant reports from the QuickBooks lists** (spec 7A; owner, 25 Dec 2026)
  The owner sent the QuickBooks report lists and asked to "include everything" the ERP has
  data for, in groups; this is group 1, financial statements and the Accountant's reports.
  - Done: profit and loss in columns (by month, by financial quarter, by division, or
    compared with the period before and the same dates last year), with "% of income" and a
    chart of each column's profit; statement of changes in equity; general ledger summary;
    adjusted trial balance (manual journals of the period as the adjustments). All on a new
    "Accountant reports" page, in Excel and PDF.
  - Control reports: entries posted into a month after it had been closed; documents
    cancelled, rejected, reversed or returned and drafts deleted, from the audit log (needs
    Audit logs: View); invoice lines with no tax code; realised and unrealised exchange gains
    and losses.
  - Report packs: a named set of reports for one moving period, emailed together as Excel or
    PDF files with the owner's note on top, daily, weekly or monthly at 6:30; each recipient
    gets only the reports their own access allows, and is told about the rest.
  - Bank reconciliation report in Excel and PDF for the current and earlier months, with
    entries posted into a reconciled month after it was finished flagged; missing and
    spoiled cheque numbers per cheque book.
  - Charts above the balance sheet, profit and loss against budget, and the receivables and
    payables ageing; delivery note lines in the report builder show the delivery address.

- [x] **P2-26d Receivables and sales reports from the QuickBooks lists** (spec 7A; owner, 25 Dec 2026)
  Group 2 of "include everything", on a new "Receivables and sales reports" page (Sales or
  Accounting: View; each reads only the documents the person may see), in Excel and PDF:
  open invoices by age (ageing detail, with a chart of the age bands); collections (overdue
  only, with phone and email); invoices with the receipts, credit notes and advances set off
  against each; delivered but not yet invoiced, at the order price; sales by salesperson
  (the maker of the quotation, before tax, in LKR); average days to pay and days late per
  customer, weighted by amount; the customer price list (last price invoiced). The report
  builder gains customer invoice lines (sales by item and customer in detail) and supplier
  invoice lines (purchases by item and supplier in detail).

- [x] **P2-26e Payables reports and contact lists from the QuickBooks lists** (spec 7A; owner, 25 Dec 2026)
  Group 3 of "include everything", on a new "Payables reports and contact lists" page, in
  Excel and PDF: bills owed by age (ageing detail: matched supplier invoices and invoices on
  vouchers, in LKR, with a chart of the age bands); bills of a period with their share of
  each payment of the voucher, debit notes and advances set off; the supplier contact list
  (Payees: View, no bank details) and the customer contact list (Sales: View). Payables
  reports need Vouchers or Accounting: View, and the Admin stays kept from money.

- [x] **P2-26f Inventory status from the QuickBooks lists** (spec 7A; owner, 25 Dec 2026)
  Group 4 of "include everything", on the stock page, in Excel and PDF: per item, on hand
  in the person's divisions, still to come on approved purchase orders, the two together,
  and the supplier and price of the last order; grouped by that supplier on request. Values
  only for the people who may see costs (Stores: View).

- [x] **P2-26g Payroll reports from the QuickBooks lists** (spec 7A; owner, 25 Dec 2026)
  Group 5 of "include everything", on a new "Payroll reports" page, in Excel and PDF: time
  summary by pay type for a division's pay month (days and hours worked, normal hours,
  overtime on working days, Sundays and holidays, leave, absent and no-pay time, from the
  attendance and the work rule as the payroll uses them; HR and payroll: View, through the
  overtime visibility); the employee list for HR without NIC, date of birth, address or
  bank details, which leave only through the personal data export.
- [x] **P2-26h Reports from SAP's standard list** (spec 7A; owner, 25 Dec 2026)
  Compared SAP's 30 standard reports with the ERP; about two thirds were already there. Added:
  stock on hand at the end of a past day (MB5B); stock against what released production
  orders still need, with what is coming and the orders behind it (MD04); capacity load of
  each moulding machine per day from the plan against the crewed shifts (CM01); fixed asset
  balances for a period per asset and class (AR01); pay items totalled by month (wage type
  reporter; totals only); leave balances for every active employee (absence quota); purchase
  request lines and production orders in the report builder, with ready-made reports for
  purchase orders by item and by supplier, requests not yet ordered and orders still to make
  (ME2M, ME2L, ME5A, COOIS). New "Planning reports" page; the rest join the stock, accountant
  and payroll report pages. All in Excel and PDF.
- [x] **P2-26i One Reports menu** (owner, 25 Dec 2026)
  All report pages in one Reports menu, grouped by area as in SAP's: Financials, Sales and
  purchasing, Inventory, Production, Human resources, with the report builder and report packs
  on top. Paths and access rules are unchanged: old links still work, and each user sees only
  the reports their role allows.
- [x] **P2-26j Who sees each report and who downloads** (spec 1.2; owner, 25 Dec 2026)
  A "See report" right per report page (given per role or per person; every role that could
  open a report keeps it at the start) and a "Download reports" right for Excel, PDF and
  emailed reports, held at the start by the Director and the Accountant only. Checked on the
  server; the screen hides what the person may not use, and the Reports menu goes when they
  have no reports. Excel and PDF added to WIP, production reports, OEE, machine hours, order
  profitability, the company snapshot and customer at a glance.
- [x] **P2-26k Download rights report by report** (spec 1.2; owner, 26 Dec 2026)
  A "Download report" right for each report beside "Download all reports and lists" (which
  keeps everyone who had it). A grid of See and Download ticks per report on Roles and on
  each person's page, saved together with one reason; each change is in the audit log.
- [x] **P2-26l Company snapshot for selected people** (spec 1.2; owner, 26 Dec 2026)
  Only the Director and the Accountant see it at the start; the Admin gives it to others in
  the Reports grid (Roles or the person's page). Tabs and divisions are limited as before.

- [x] **P2-27 Pay Now and invoice tracking** (spec 7A)
  The emailed invoice links to a customer page with the PDF, a Pay Now button through a Sri
  Lankan gateway (e.g. PayHere) and the bank transfer details; the invoice history shows sent,
  viewed, paid and deposited. Needs the company's gateway account (question 9).
  - Done, as the owner decided on 3 Nov 2026 (question 9: no gateway, OnePay links sent by
    hand, no Pay Now button). The email of an issued tax invoice now ends with a secret link
    (made once per invoice, 32 random bytes) to a customer page with no sign-in: the invoice's
    number, dates, amount and what is still to pay, its PDF, and the company's bank accounts
    in the invoice's currency (its division's first) with the invoice number as the
    reference; "to pay by card, reply and we will send a payment link". Opening the page or
    the PDF is recorded as viewed (insert-only). Sales or the Accountant record a OnePay link
    sent (https link, amount, date, note; insert-only). The invoice page shows where it
    stands (open, overdue, partly paid, paid) and its history: issued, emailed, viewed, OnePay
    links, each payment (with its status), cheques deposited, credit notes. The card payment
    itself is recorded as a card receipt as before (P2-07).

## H. Migration and go-live

- [x] **P2-28 Migration** (spec 6.1, "Migration at go-live")
  Excel templates, checked first and all or nothing: opening trial balance, open customer and
  supplier balances by invoice, open sales orders, the fixed asset register with accumulated
  depreciation, stock on hand with value. Totals must agree with the trial balance.
  - Owner's QuickBooks exports received 3 Nov 2026 (as at 31 Oct 2026; kept out of the
    repository: business data). Layouts to read, one sheet each, values in alternate columns
    with empty spacer columns between:
    - Trial balance: title row with the date ("Oct 31, 26"), then "Debit"/"Credit"; one row
      per account in column B (sub-accounts as "Parent:Child"), debit in C, credit in E; a
      "TOTAL" row in column A.
    - A/R aging detail ("open invoices"): grouped by customer (a name row, the lines, a
      "Total <customer>" row); columns Type, Date, Num, P. O. no, Terms, Due Date, Class,
      Ageing, Open Balance; types Invoice, Payment, Credit Note, Cheque, General Journal.
    - A/P aging detail ("open bills"): grouped by age band (Current, 1 - 30, 31 - 60, 61 - 90,
      > 90 with "Total ..." rows); columns Type, Date, Num, Name, Due Date, Ageing, Open
      Balance; types Bill, Bill Pmt -Cheque, Cheque, Credit, Deposit, General Journal.
    - Item list: Item ("Parent:Child" for sub-items), Description, Type (Stock Part, Non-stock
      Part, Service, VAT Item...), Cost, Price, VAT Code, VAT Code for Purchases, Quantity On
      Hand, Reorder Pt (Min), Quantity On Purchase Order, Preferred Supplier.
  - Findings sent to the owner for the Accountant to clear in QuickBooks before go-live: the
    trial balance is out by 6,750.00; about 970 customer payments (-222.6 million) are not
    applied to invoices, the debtors accounts have credit balances and Undeposited Funds holds
    218.2 million; supplier cheques and credits are not matched to bills (A/P aging -5.4
    million); Opening Balance Equity 20.3 million and Uncategorized income/expenses to clear.
  - Owner, 3 Nov 2026: the Accountant will fix all of these in QuickBooks before migrating;
    the report formats and templates stay the same, so P2-28 reads these four layouts.
  - Part 1 done (opening balances): Accounts → Opening balances from QuickBooks. The
    Accountant uploads the four QuickBooks exports as they are; they are checked first and
    nothing is made while anything is wrong: the trial balance balances (and its TOTAL row
    agrees), every QuickBooks account is found in the chart (full "Parent:Child" name, the
    number when QuickBooks shows "1010 · Name", or a unique name), open invoices add up to
    debtors and open bills to creditors, every customer and supplier is found by name; the
    item list's stock value is compared with the stock accounts (a warning). Then one
    opening entry, dated the trial balance's date, is made for the Director to approve
    ("opening_balances", seeded with a 1-day reminder): balance sheet accounts at their
    balances; debtors per customer and creditors per supplier; stock accounts against
    Opening balance equity (the opening stock count posts the stock value itself); income
    and costs as one line to Retained earnings. Posted once, never changed (database).
    Stock on hand: Stores → Opening stock (P16-15); fixed asset register with depreciation
    charged: Fixed assets (P2-19).
  - Part 2 done (open invoices and bills): on the same page, once the opening balances are
    posted, the A/R and A/P ageing are read line by line. Each open invoice becomes a tax
    invoice marked "opening" (number QB-<QuickBooks number>, no sales order, no lines, no
    entry of its own, in LKR, for what is still open; division from its Class, otherwise the
    one chosen, HO by default); each open bill a posted supplier invoice marked "opening"
    (number QB00001..., the supplier's number kept, duplicates refused as for any invoice).
    Unapplied payments and credits are taken off the party's oldest documents (listed as a
    warning); a party with more credit than documents, a missing number or date, an unknown
    party, or a total that differs from that party's opening balance stops it; each side is
    brought over once. They then appear in the agings, are paid by receipts and vouchers like
    any other, and are not printed or emailed (their copy is in QuickBooks).
  - Practice run with made-up QuickBooks files (23 Dec 2026): part 1 now also refuses a
    customer whose payments and credits are more than their open invoices (or a supplier
    paid more than their bills), since part 2 could never bring them over once posted; lists
    Undeposited Funds, QuickBooks' Opening Balance Equity, Uncategorized accounts and
    unapplied payments as warnings, shown to the Director on the document; treats an account
    with the detail type Inventory (QuickBooks' "Inventory Asset") as stock. Part 2 matches a
    class to a division by code, name or part of the name, and refuses a class that matches
    none (it used to fall back to HO). The A/R ageing may also be grouped by age band with
    a Name column; "Non-inventory Part" items are not stock.

- [ ] **P2-29 Parallel run, user acceptance testing and go-live** (spec 8.2)
  One month entered in both systems; the trial balance, receivables, payables and bank
  balances compared and differences explained; test scripts per role; the auditors and the
  owner sign off; the current system stops.
  - Tools done (the task stays open until the sign-off): test scripts per role, the
    parallel-run steps and the sign-off sheets in docs/uat-scripts.md; Accounts → Parallel
    run: compare with QuickBooks (Financial reports: View), which reads QuickBooks' trial
    balance and A/R and A/P ageing as at a date and lists every account, customer and
    supplier whose balance differs from the ERP's at that date (differences first, nothing
    posted). Remaining: the parallel month, the auditors' and owner's sign-off, go-live.

- [ ] **P2-30 Catch-up from the audited accounts at 31 March 2026** (owner, 26 Dec 2026; spec
  6.1, 8.2). The ERP starts from the audited accounts at 31 March 2026; every document from
  1 April 2026 to 31 March 2027 is entered again from QuickBooks; everyone starts new work in
  the ERP on 1 April 2027. About 40 customer invoices a month, typed (no invoice import);
  imports for bills, receipts and payments wait for their numbers per month. Plan:
  https://claude.ai/artifact/EpeJXi27vMZ2Kc98stEX2Z
  - [x] Part 1: the catch-up period and past sales invoices. Accounting periods → Catch-up
    period: the Director opens it once for whole months, moves its last month with a reason,
    and closes it at go-live (no drafts left); one period, never deleted, closed for good
    (database). Sales → Past invoices: a quick form (division, date, number as printed,
    customer, lines with tax code and a tooling tick, the printed total); after recording,
    the form keeps the division, date and tax code for the next one. Recording (the right to
    issue tax invoices) refuses a number used before or given by the ERP and keeps it so
    the ERP never gives it; checks the number's form for the division and month (another
    form must be confirmed); works out the taxes at the invoice date's rates and refuses a
    total that differs from the printed one; posts Dr Accounts receivable (customer), Cr
    sales or tooling and the taxes, dated the invoice date (closed months refused). No
    order, delivery note, stock or credit check; never printed or emailed. Missing running
    numbers per division and month are listed. A normal tax invoice cannot be dated inside
    the open catch-up period. Catch-up invoice lines alone have no delivery note line, and an
    invoice never stops or starts being catch-up (database).
  - [x] Part 2: past credit notes. A credit note dated inside the open catch-up period was
    issued in QuickBooks: it needs the number and total printed on it, is approved as usual
    (the Director, or a person given the right), and on approval takes that number (refused
    if used before; kept so the ERP never gives it) once its total agrees with the printed
    one. No goods come back into stock; never printed.
  - [x] Part 3: past vouchers. A new voucher may be given a date inside the open catch-up
    period ("Past voucher dated"): it is numbered for that day (PP + that date), its bills
    need no "more than 2 months old" tick and are not refused at a year old, and when the
    Director approves it the bill is booked as owed on that day. It still needs all three
    approvals and never the same person twice; its date never changes. The Director's
    approval page already filters by date and ticks all shown, so a month is approved at
    once. Receipts and payments already take their own past dates.
    The month list: on Vouchers with the status Draft (or Returned) and a date range, the
    Clerk sends all shown to the Accountant at once ("Send all shown"; all or nothing, each
    checked as if sent on its own). On Approve vouchers the Accountant sees "Code first" on
    a voucher still to code, and "Approve all" ticks only the coded ones, so a month is
    coded one by one and approved together. The Director approves a month as before.
  - [x] Part 4: each month compared with QuickBooks' trial balance, debtors and creditors.
    Nothing new: the parallel-run comparison (P2-29) already takes QuickBooks' trial balance
    and A/R and A/P ageing at any month end and lists every difference.
  - [x] Part 5: the go-live stock count adjusts the stock account; a monthly payroll journal.
    Opening balances dated the day before the catch-up start keep the audited stock in the
    stock accounts (not against Opening balance equity). An opening stock count dated on or
    after the catch-up start sets each stock account to the counted value per division; the
    difference goes to Stock adjustments in that division, and stock held without a
    division (the opening balances) is shared over the divisions by their counted value.
    The payroll of each catch-up month is a manual journal dated in that month (no new
    screen), approved by the Director.

---

## Questions for the owner

None blocks P2-01 to P2-03. Each names the tasks that need its answer.

1. **The current accounting system.** What is it (QuickBooks, Tally, Excel or other), and can
   it export the trial balance and open invoices to Excel? (P2-28)
   - Owner, 3 Nov 2026: QuickBooks; it exports to Excel. P2-28 reads QuickBooks' own Excel
     exports (trial balance, open invoices and bills, item list) as well as the templates.
2. **Financial year and start date.** Is the financial year April to March? Phase 2 is
   easiest to start on the first day of a financial year (e.g. 1 April 2027). (P2-23, P2-28,
   P2-29)
   - Owner, 3 Nov 2026: yes, April to March. Go-live on 1 April (of the year agreed).
3. **Approvals.** Who approves manual journals and credit notes: the Director always, or the
   Accountant up to a limit? (P2-01, P2-06)
   - Credit notes, answered 3 Nov 2026: the Director, and anyone the Admin gives the right to,
     confirmed by the Director. Manual journals: still the Director.
4. **Finished goods before Phase 3.** Should delivery notes reduce a finished-goods stock now,
   or only record what was delivered until production is built in Phase 3? (P2-04, P2-18)
   - Default taken on 3 Nov 2026 (the recommendation, no answer yet): only record what was
     delivered; finished-goods stock starts with production in Phase 3. The owner can still
     choose otherwise before P2-18.
5. **Credit limits.** When a customer is over their limit or overdue: warn only, or block new
   orders and invoices until the Director allows it? (P2-08)
   - Owner, 3 Nov 2026: block. A customer over their credit limit or with overdue invoices
     gets no new sales order or tax invoice until the Director allows it (for that document).
6. **Withholding tax.** Does SML deduct WHT on any payments (rent, services, interest)? To
   confirm with the tax advisor. (P2-12)
   - Owner, 3 Nov 2026: currently no. P2-12 is built switched off (no WHT unless the
     Accountant sets it up), so it costs nothing until it is needed.
7. **Opening stock.** Count the stores and load the balances at Phase 1.6 go-live, or at
   Phase 2 go-live? (P2-18, P2-28)
8. **Depreciation.** The method and rate per asset class (straight line or reducing balance),
   as the auditors agree. (P2-19)
   - Owner, 3 Nov 2026, asked which classes: proposed list sent (land, buildings, plant and
     machinery, moulds and tooling, motor vehicles, furniture and fittings, office and computer
     equipment); methods and rates to be agreed with the auditors.
9. **Payment gateway.** Will SML open a PayHere (or other) merchant account for Pay Now? If
   not yet, P2-27 waits. (P2-27)
   - Owner, 3 Nov 2026: no gateway account. When a customer asks to pay by card, SML sends
     them a payment link from **OnePay** (owner, 3 Nov 2026). P2-27 becomes: invoice tracking
     (sent, viewed, paid) and recording the OnePay link sent for an invoice and the card
     payment received; no Pay Now button.
10. **Order of release.** Build all of Phase 2 and go live once, or release in stages (for
    example sales invoicing and receipts first, while the current system still keeps the
    books)? (all)
    - Owner, 3 Nov 2026: all at once.
11. **Who issues tax invoices.** Answered 3 Nov 2026: the Director and the Accountant, and the
    salespeople the Admin chooses (not every salesperson). Built as the special action "Issue
    tax invoices": held by the Director and Accountant roles, granted to a salesperson one by
    one on their user page (a sensitive grant the Director confirms). Sales or the Accountant
    prepare the draft. (P2-05) The Sales Manager too is granted it only when the Admin sets it
    and the Director confirms (owner, 3 Nov 2026).
12. **Customer receipts (P2-07).** Defaults taken on 3 Nov 2026, the owner can change them:
    the Accountant approves receipts (as for advances); a customer who pays more than the
    invoices chosen has the extra recorded as an advance; cheques dated more than six months
    ahead or older than six months are refused; card payments (OnePay links) are recorded as
    money into the bank account they reach.
    - Owner, 3 Nov 2026: the Accountant approves receipts, and the Admin can give that right
      to any other person on the user page, confirmed by the Director (built as the action
      "Approve customer receipts and advances", for receipts and advances alike). The extra
      recorded as an advance is set off automatically against the customer's next invoice,
      or any later one, after the advances of that invoice's own order.
13. **Who changes credit limits and payment terms (P2-08).** Today salespeople can change
    them on the customer, which would let them lift their own customer's credit hold.
    Recommended: only the Accountant or the Director.
    - Owner, 3 Nov 2026: yes. Built as the action "Change customers' credit limits and payment
      terms" (Accountant and Director roles; a grant to anyone else is sensitive). On the
      customer page they are read-only for Sales; the Accountant or Director changes them in
      the "Credit terms" box, with a reason. A new customer starts with 30 days and no limit;
      a customer import changing them is refused for anyone without the right.
14. **VAT on export invoices (P2-09).** The ERP charges whatever the tax code on each line
    says. Exports of goods are normally zero-rated for VAT and SSCL does not apply, but the tax
    advisor should confirm. Recommended: the Accountant adds a tax code "Zero-rated export"
    (VAT at 0%) on Accounts -> Taxes and Sales use it on export quotations. Asked 3 Nov 2026.
    - Owner, 3 Nov 2026: exports of goods are zero-rated for VAT (0%) and SSCL does not
      apply; local customers who pay in a foreign currency are charged VAT and SSCL as usual.
      Built: the tax code ZERO-RATED (no tax), put on every quotation, proforma, sales order
      and invoice line for a customer marked "Export customer", whatever code was chosen. The
      currency does not decide it.
