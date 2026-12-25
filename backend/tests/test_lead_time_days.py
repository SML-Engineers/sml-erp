"""The delivery lead time is entered in days (25 Dec 2026): a plain number means days on the
printed quotation, proforma and costing sheet, and for the sales order's delivery date.
Older quotations typed in words ("2 weeks", "ex stock") still read as they were typed."""

from datetime import date

import pytest

from apps.sales.document_pdf import lead_time_words
from apps.sales.orders import lead_time_date


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("14", "14 days"),
        (" 21 ", "21 days"),
        ("1", "1 day"),
        ("2 weeks", "2 weeks"),
        ("10 working days", "10 working days"),
        ("ex stock", "ex stock"),
        ("", ""),
    ],
)
def test_a_plain_number_prints_as_days(text, expected):
    assert lead_time_words(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("14", date(2026, 12, 14)),
        ("0", date(2026, 11, 30)),
        ("3 weeks", date(2026, 12, 21)),
    ],
)
def test_a_plain_number_gives_the_delivery_date_in_days(text, expected):
    assert lead_time_date(text, date(2026, 11, 30)) == expected
