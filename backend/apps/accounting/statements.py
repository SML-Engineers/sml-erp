"""More financial statements, as in QuickBooks (owner, 25 Dec 2026).

- Profit and loss with columns: by month, by financial quarter, by division side by side
  (with the company total), or compared with the period before and the same period last
  year; each column can show its % of income.
- Statement of changes in equity for a period: each equity account's opening balance, what
  moved it and its closing balance, with the profit of the period.
- General ledger summary: each account's opening balance, debits, credits and closing
  balance for a period.
- Adjusted trial balance: each account's balance before the manual journals of the period,
  those journals, and the balance after them.

All are read from posted journal lines only, through the same rules as the profit and loss
and the balance sheet (merged accounts under the remaining one, the year-end close left out
of the profit and loss, inter-division repairs left out of the company total).
"""

from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q, Sum

from apps.core.models import Division

from . import journal, services
from .catalogue import PROFIT_AND_LOSS, TYPES
from .reports import ZERO, _accounts, _order, _split, balances
from .services import AccountingError

COLUMNS = ("month", "quarter", "division", "compare")
NO_DIVISION = "none"  # lines carrying no division (QuickBooks' "unclassified")
MAX_COLUMNS = 24
INCOME_TYPES = ("income", "other_income")
ADJUSTING = ("manual_journal",)  # journals the Accountant entered and the Director approved
HUNDRED = Decimal("100")


def _month_start(day: date, forward: int = 0) -> date:
    index = day.year * 12 + day.month - 1 + forward
    return date(index // 12, index % 12 + 1, 1)


def _year_back(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


def pnl_columns(date_from: date, date_to: date, how: str) -> list[dict]:
    """The columns of a profit and loss: each a label, its dates and its division."""
    from .budgets import year_start_of

    if date_to < date_from:
        raise AccountingError("The end date is before the start date.")
    if how not in COLUMNS:
        raise AccountingError("Show the columns by month, quarter, division or comparison.")
    columns: list[dict] = []
    if how in ("month", "quarter"):
        step = 1 if how == "month" else 3
        start = date_from.replace(day=1)
        if how == "quarter":
            year = year_start_of(date_from)
            months = (start.year - year.year) * 12 + start.month - year.month
            start = _month_start(year, (months // 3) * 3)
        while start <= date_to:
            end = _month_start(start, step) - timedelta(days=1)
            label = f"{start:%b %Y}" if step == 1 else f"{start:%b}–{end:%b %Y}"
            columns.append(
                {
                    "key": f"c{len(columns)}",
                    "label": label,
                    "from": max(start, date_from),
                    "to": min(end, date_to),
                    "division": None,
                }
            )
            start = _month_start(start, step)
            if len(columns) > MAX_COLUMNS:
                raise AccountingError(f"Choose a period of at most {MAX_COLUMNS} columns.")
    elif how == "division":
        for d in Division.objects.filter(is_active=True).order_by("code"):
            columns.append(
                {"key": d.code, "label": d.code, "from": date_from, "to": date_to, "division": d}
            )
        columns.append(
            {
                "key": "none",
                "label": "No division",
                "from": date_from,
                "to": date_to,
                "division": NO_DIVISION,
            }
        )
    else:
        days = (date_to - date_from).days + 1
        before_to = date_from - timedelta(days=1)
        # A whole number of months compares with the same number of months before.
        whole = date_from.day == 1 and (date_to + timedelta(days=1)).day == 1
        if whole:
            months = (date_to.year - date_from.year) * 12 + date_to.month - date_from.month + 1
            before_from = _month_start(date_from, -months)
        else:
            before_from = date_from - timedelta(days=days)
        columns = [
            {
                "key": "now",
                "label": f"{date_from:%d/%m/%Y}–{date_to:%d/%m/%Y}",
                "from": date_from,
                "to": date_to,
                "division": None,
            },
            {
                "key": "before",
                "label": f"{before_from:%d/%m/%Y}–{before_to:%d/%m/%Y}",
                "from": before_from,
                "to": before_to,
                "division": None,
            },
            {
                "key": "last_year",
                "label": f"{_year_back(date_from):%d/%m/%Y}–{_year_back(date_to):%d/%m/%Y}",
                "from": _year_back(date_from),
                "to": _year_back(date_to),
                "division": None,
            },
        ]
    return columns


def profit_and_loss_columns(
    date_from: date,
    date_to: date,
    how: str,
    division: Division | None = None,
) -> dict:
    """Accounts down the side, the columns across, with subtotals per account type, the
    profit and each column's % of income. Income positive, costs negative, as in the
    profit and loss."""
    columns = pnl_columns(date_from, date_to, how)
    figures = {}
    for c in columns:
        where = c["division"] if how == "division" else division
        if where == NO_DIVISION:
            figures[c["key"]] = _unassigned(c["from"], c["to"])
        else:
            figures[c["key"]] = journal.profit_and_loss(c["from"], c["to"], where)
    if how == "division" and not any(figures["none"].values()):
        columns = [c for c in columns if c["key"] != "none"]
        del figures["none"]
    total_key = None
    if how in ("month", "quarter"):
        total_key = "total"
        figures["total"] = journal.profit_and_loss(date_from, date_to, division)
    elif how == "division":
        total_key = "total"
        figures["total"] = journal.profit_and_loss(date_from, date_to, None)
    keys = [c["key"] for c in columns] + ([total_key] if total_key else [])
    refs = _accounts({pk for f in figures.values() for pk in f})
    income = {
        k: sum((v for pk, v in figures[k].items() if refs[pk].account_type in INCOME_TYPES), ZERO)
        for k in keys
    }

    def cells(values: dict) -> dict:
        out = {}
        for k in keys:
            amount = values.get(k, ZERO) + ZERO
            out[k] = f"{amount:.2f}"
            out[f"{k}_pct"] = (
                f"{(amount * HUNDRED / income[k]).quantize(Decimal('0.1'))}" if income[k] else None
            )
        return out

    rows = []
    by_type: OrderedDict = OrderedDict()
    for pk in sorted(refs, key=lambda pk: _order(refs[pk])):
        by_type.setdefault(refs[pk].account_type, []).append(pk)
    for kind, pks in by_type.items():
        subtotal = {k: ZERO for k in keys}
        for pk in pks:
            values = {k: figures[k].get(pk, ZERO) for k in keys}
            for k in keys:
                subtotal[k] += values[k]
            ref = refs[pk]
            rows.append(
                {
                    "kind": "account",
                    "account": {"id": ref.id, "number": ref.number, "name": ref.name},
                    "type": TYPES[kind][0],
                    "label": f"{ref.number} {ref.name}".strip(),
                    **cells(values),
                }
            )
        rows.append(
            {
                "kind": "subtotal",
                "label": f"Total {TYPES[kind][0].lower()}",
                "type": TYPES[kind][0],
                **cells(subtotal),
            }
        )
    profit = {k: sum(figures[k].values(), ZERO) for k in keys}
    rows.append({"kind": "total", "label": "Profit (loss)", "type": "", **cells(profit)})
    out_columns = [
        {"key": c["key"], "label": c["label"], "from": c["from"], "to": c["to"]} for c in columns
    ]
    if total_key:
        label = "Company" if how == "division" else "Total"
        out_columns.append({"key": "total", "label": label, "from": date_from, "to": date_to})
    if how == "compare":
        for row in rows:
            for other in ("before", "last_year"):
                change = Decimal(row["now"]) - Decimal(row[other])
                row[f"{other}_change"] = f"{change:.2f}"
    return {"columns": out_columns, "rows": rows}


def _unassigned(date_from: date, date_to: date) -> dict[int, Decimal]:
    """Profit and loss lines with no division, per account (income positive)."""
    from .models import JournalLine

    pnl = [code for code, (_, section, _) in TYPES.items() if section == PROFIT_AND_LOSS]
    lines = JournalLine.objects.filter(
        entry__entry_date__gte=date_from,
        entry__entry_date__lte=date_to,
        account__account_type__in=pnl,
        division__isnull=True,
    ).exclude(
        Q(entry__source_type="year_end_close") | Q(entry__reversal_of__source_type="year_end_close")
    )
    totals = {
        r["account"]: (r["c"] or ZERO) - (r["d"] or ZERO)
        for r in lines.values("account").annotate(d=Sum("debit"), c=Sum("credit"))
    }
    return services.roll_up(totals)


# --- Statement of changes in equity ----------------------------------------------------------


def _pnl_profit(date_from: date | None, date_to: date) -> Decimal:
    """The profit of the period (credit minus debit on profit and loss accounts), the
    year-end close left out."""
    pnl = [code for code, (_, section, _) in TYPES.items() if section == PROFIT_AND_LOSS]
    from .models import JournalLine

    lines = JournalLine.objects.filter(
        entry__entry_date__lte=date_to, account__account_type__in=pnl
    ).exclude(
        Q(entry__source_type="year_end_close") | Q(entry__reversal_of__source_type="year_end_close")
    )
    if date_from is not None:
        lines = lines.filter(entry__entry_date__gte=date_from)
    found = lines.aggregate(d=Sum("debit"), c=Sum("credit"))
    return (found["c"] or ZERO) - (found["d"] or ZERO)


def equity_changes(date_from: date, date_to: date) -> dict:
    """Each equity account (credit balances positive): opening, the year-end close carried
    in, other movements, closing; then the profit not yet closed to retained earnings, so
    the closing total equals equity on the balance sheet. Company only: equity belongs to
    the company (spec 3.1)."""
    if date_to < date_from:
        raise AccountingError("The end date is before the start date.")
    from .models import JournalLine

    day_before = date_from - timedelta(days=1)
    opening = balances(day_before)
    closing = balances(date_to)
    moved = JournalLine.objects.filter(
        entry__entry_date__gte=date_from,
        entry__entry_date__lte=date_to,
        account__account_type="equity",
    )
    closes = {
        r["account"]: (r["c"] or ZERO) - (r["d"] or ZERO)
        for r in moved.filter(
            Q(entry__source_type="year_end_close")
            | Q(entry__reversal_of__source_type="year_end_close")
        )
        .values("account")
        .annotate(d=Sum("debit"), c=Sum("credit"))
    }
    closes = services.roll_up(closes)
    every = _accounts(set(opening) | set(closing) | set(closes))
    refs = {pk: r for pk, r in every.items() if r.account_type == "equity"}

    def unclosed(found: dict) -> Decimal:
        return -sum(
            (v for pk, v in found.items() if TYPES[every[pk].account_type][1] == PROFIT_AND_LOSS),
            ZERO,
        )

    rows = []
    totals = {"opening": ZERO, "profit": ZERO, "other": ZERO, "closing": ZERO}
    for pk in sorted(refs, key=lambda pk: _order(refs[pk])):
        o, c = -opening.get(pk, ZERO) + ZERO, -closing.get(pk, ZERO) + ZERO
        p = closes.get(pk, ZERO) + ZERO
        row = {
            "label": f"{refs[pk].number} {refs[pk].name}".strip(),
            "account": {"id": pk, "number": refs[pk].number, "name": refs[pk].name},
            "opening": o,
            "profit": p,
            "other": c - o - p,
            "closing": c,
        }
        rows.append(row)
    # Profit not yet carried to retained earnings: all profit and loss to the date, the
    # year-end close included (it empties the closed years).
    unclosed_before, unclosed_after = unclosed(opening), unclosed(closing)
    profit = _pnl_profit(date_from, date_to)
    rows.append(
        {
            "label": "Profit not yet closed to retained earnings",
            "account": None,
            "opening": unclosed_before + ZERO,
            "profit": profit + ZERO,
            "other": unclosed_after - unclosed_before - profit + ZERO,
            "closing": unclosed_after + ZERO,
        }
    )
    for row in rows:
        for k in totals:
            totals[k] += row[k]
    rows.append({"label": "Total equity", "account": None, "kind": "total", **totals})
    return {"rows": [_money_row(r) for r in rows], "profit": f"{profit:.2f}"}


def _money_row(row: dict) -> dict:
    return {k: (f"{v:.2f}" if isinstance(v, Decimal) else v) for k, v in row.items()} | {
        "kind": row.get("kind", "account" if row.get("account") else "profit")
    }


# --- General ledger summary and adjusted trial balance ---------------------------------------


def ledger_summary(date_from: date, date_to: date, division: Division | None = None) -> list:
    """Per account: opening balance, debits, credits, closing balance (debit positive)."""
    from .models import JournalLine

    if date_to < date_from:
        raise AccountingError("The end date is before the start date.")
    opening = balances(date_from - timedelta(days=1), division)
    lines = JournalLine.objects.filter(
        entry__entry_date__gte=date_from, entry__entry_date__lte=date_to
    )
    if division is not None:
        lines = lines.filter(division=division)
    debits: dict[int, Decimal] = {}
    credits: dict[int, Decimal] = {}
    for r in lines.values("account").annotate(d=Sum("debit"), c=Sum("credit")):
        debits[r["account"]] = r["d"] or ZERO
        credits[r["account"]] = r["c"] or ZERO
    debits, credits = services.roll_up(debits), services.roll_up(credits)
    ids = set(opening) | set(debits) | set(credits)
    refs = _accounts(ids)
    rows = []
    for pk in sorted(refs, key=lambda pk: _order(refs[pk])):
        o, d, c = opening.get(pk, ZERO), debits.get(pk, ZERO), credits.get(pk, ZERO)
        if not (o or d or c):
            continue
        rows.append(
            {"account": refs[pk], "opening": o, "debit": d, "credit": c, "closing": o + d - c}
        )
    return rows


def adjusted_trial_balance(
    date_from: date, date_to: date, division: Division | None = None
) -> list:
    """Per account at the end date: the balance before the manual journals dated in the
    period, those journals (net), and the adjusted balance, each as debit or credit."""
    from .models import JournalLine

    if date_to < date_from:
        raise AccountingError("The end date is before the start date.")
    closing = balances(date_to, division)
    lines = JournalLine.objects.filter(
        entry__entry_date__gte=date_from,
        entry__entry_date__lte=date_to,
        entry__source_type__in=ADJUSTING,
    )
    if division is not None:
        lines = lines.filter(division=division)
    adjust = services.roll_up(
        {
            r["account"]: (r["d"] or ZERO) - (r["c"] or ZERO)
            for r in lines.values("account").annotate(d=Sum("debit"), c=Sum("credit"))
        }
    )
    refs = _accounts(set(closing) | set(adjust))
    rows = []
    for pk in sorted(refs, key=lambda pk: _order(refs[pk])):
        after = closing.get(pk, ZERO)
        change = adjust.get(pk, ZERO)
        before = after - change
        if not (after or change):
            continue
        bd, bc = _split(before)
        rows.append(
            {
                "account": refs[pk],
                "before_debit": bd,
                "before_credit": bc,
                "adjust_debit": change if change > 0 else ZERO,
                "adjust_credit": -change if change < 0 else ZERO,
                "debit": _split(after)[0],
                "credit": _split(after)[1],
            }
        )
    return rows
