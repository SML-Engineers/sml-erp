"""Payroll reports from the QuickBooks lists (owner, 25 Dec 2026, group 5).

- Employee list: number, name, division, section, designation, type, phone, email and
  dates, for HR (HR and payroll: Enter or Approve), in Excel or PDF. NIC, date of birth,
  address and bank details are left out: those leave the system only through the personal
  data export, which needs its own permission.
- Time summary by pay type: per employee for a division and month, the days and hours
  worked, normal hours, overtime on working days, Sundays and holidays, leave, absent and
  no-pay time, from the attendance and the division's work rule, as the payroll uses them."""

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import exports
from apps.core.access import division_scope
from apps.core.exports import Column
from apps.core.permissions import AreaAccess

from . import attendance, employees, overtime, periods
from .models import Employee
from .overtime import OvertimeError


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


def _hours(minutes: int) -> str:
    return f"{minutes / 60:.2f}"


class _Reports(APIView):
    permission_classes = [AreaAccess]
    access_area = "hr_payroll"
    access_write_level = "view"


class EmployeeListView(_Reports):
    """?include_left=1 adds those who have left; ?export=xlsx|pdf."""

    def get(self, request):
        if not employees.can_view(request.user):
            return Response({"detail": "The employee list is for HR."}, status=403)
        rows = employees.visible(request.user).order_by("number")
        if request.query_params.get("include_left") not in ("1", "true"):
            rows = rows.filter(is_active=True)
        out = [
            {
                "number": e.number,
                "name": e.full_name,
                "division": e.division.code,
                "section": e.section.code if e.section else "",
                "designation": e.designation,
                "type": e.get_employment_type_display(),
                "category": e.get_category_display(),
                "phone": e.phone,
                "email": e.email,
                "epf_no": e.epf_no,
                "join_date": e.join_date,
                "leaving_date": e.leaving_date,
            }
            for e in rows[:5000]
        ]
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            return exports.response(
                fmt,
                title="Employee list",
                subtitle=f"At {timezone.localdate():%d/%m/%Y}",
                columns=[
                    Column("number", "No.", width=0.6),
                    Column("name", "Name", width=2),
                    Column("division", "Div.", width=0.5),
                    Column("section", "Section", width=0.8),
                    Column("designation", "Designation", width=1.4),
                    Column("type", "Type", width=0.9),
                    Column("phone", "Phone"),
                    Column("email", "Email", width=1.6),
                    Column("epf_no", "EPF no.", width=0.7),
                    Column("join_date", "Joined", "date"),
                    Column("leaving_date", "Left", "date"),
                ],
                rows=out,
                filename="employee-list",
                user=request.user,
                totals=False,
            )
        return Response({"rows": out})


class TimeSummaryView(_Reports):
    """?division=WS&month=YYYY-MM: hours by pay type per employee; ?export=xlsx|pdf."""

    def get(self, request):
        month = request.query_params.get("month") or periods.last_pay_month().isoformat()[:7]
        divisions = list(division_scope(request.user).filter(is_active=True).order_by("code"))
        code = request.query_params.get("division") or (divisions[0].code if divisions else "")
        try:
            division, first, confirmed, rows = overtime.division_month(request.user, code, month)
            summary = {
                s.employee.pk: s
                for s in attendance.month_summary_for(
                    Employee.objects.filter(pk__in=[m.employee.pk for m in rows]), division, first
                )
            }
        except (OvertimeError, attendance.AttendanceError) as error:
            return _error(error)
        out = []
        for m in rows:
            s = summary[m.employee.pk]
            overtime_minutes = m.ot_working + m.ot_sunday + m.ot_holiday
            out.append(
                {
                    "number": m.employee.number,
                    "name": m.employee.full_name,
                    "section": m.employee.section.code if m.employee.section else "",
                    "days_worked": s.days_worked,
                    "worked": _hours(s.minutes_worked),
                    "normal": _hours(max(s.minutes_worked - overtime_minutes, 0)),
                    "ot_working": _hours(m.ot_working),
                    "ot_sunday": _hours(m.ot_sunday),
                    "ot_holiday": _hours(m.ot_holiday),
                    "leave_days": f"{s.leave_days:.1f}",
                    "absent_days": s.absent_days,
                    "nopay": _hours(m.nopay_minutes),
                }
            )
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            return exports.response(
                fmt,
                title=f"Time summary by pay type, {division.code}",
                subtitle=f"{periods.label(first)}; hours"
                + ("" if confirmed else "; attendance not yet confirmed"),
                columns=[
                    Column("number", "No.", width=0.6),
                    Column("name", "Name", width=2),
                    Column("days_worked", "Days worked", "number", width=0.7),
                    Column("worked", "Worked", "number", width=0.7),
                    Column("normal", "Normal", "number", width=0.7),
                    Column("ot_working", "OT working day", "number", width=0.8),
                    Column("ot_sunday", "OT Sunday", "number", width=0.7),
                    Column("ot_holiday", "OT holiday", "number", width=0.7),
                    Column("leave_days", "Leave days", "number", width=0.7),
                    Column("absent_days", "Absent days", "number", width=0.7),
                    Column("nopay", "No-pay hours", "number", width=0.7),
                ],
                rows=out,
                filename=f"time-summary-{division.code}-{first:%Y-%m}",
                user=request.user,
            )
        return Response(
            {
                "month": first.isoformat()[:7],
                "period": periods.label(first),
                "division": division.code,
                "divisions": [d.code for d in divisions],
                "confirmed": confirmed,
                "rows": out,
            }
        )


class PayItemsView(_Reports):
    """Pay items totalled by month (SAP's wage type reporter). ?from=YYYY-MM&to=YYYY-MM
    &division=; ?export=xlsx|pdf. HR, the Director and the Accountant (totals only)."""

    def get(self, request):
        from apps.core.access import effective_access

        from . import item_reports

        user = request.user
        if not (employees.can_view(user) or effective_access(user).has("accounting", "view")):
            return Response({"detail": "Only HR, the Director and the Accountant."}, status=403)
        p = request.query_params
        data = item_reports.pay_items(user, p.get("from"), p.get("to"), p.get("division") or None)
        fmt = (p.get("export") or "").lower()
        if fmt in exports.FORMATS:
            columns = [
                Column("code", "Code", "text", 10),
                Column("name", "Pay item", "text", 24),
                *[Column(m, m, "money") for m in data["months"]],
                Column("total", "Total", "money"),
            ]
            return exports.response(
                fmt,
                title="Pay items by month",
                subtitle=f"Approved payrolls, {data['from']:%m/%Y} to {data['to']:%m/%Y}",
                columns=columns,
                rows=[r | r["months"] for r in data["rows"]],
                filename="pay-items",
                user=user,
            )
        return Response(
            data
            | {
                "rows": [
                    r
                    | {"months": {m: f"{v:.2f}" for m, v in r["months"].items()}}
                    | {"total": f"{r['total']:.2f}"}
                    for r in data["rows"]
                ]
            }
        )


class LeaveBalancesView(_Reports):
    """Leave balances of every active employee for a year (SAP's absence quota).
    ?year=&division=; ?export=xlsx|pdf. HR only."""

    def get(self, request):
        from . import item_reports

        if not employees.can_view(request.user):
            return Response({"detail": "Leave balances are for HR."}, status=403)
        p = request.query_params
        try:
            year = int(p.get("year") or timezone.localdate().year)
        except ValueError:
            return _error("Give the year, for example 2027.")
        data = item_reports.leave_balances(request.user, year, p.get("division") or None)
        fmt = (p.get("export") or "").lower()
        if fmt in exports.FORMATS:
            columns = [
                Column("number", "No", "text", 8),
                Column("name", "Employee", "text", 24),
                Column("division", "Division", "text", 8),
            ]
            for k in data["kinds"]:
                columns += [
                    Column(f"{k['code']}_granted", f"{k['code']} granted", "number"),
                    Column(f"{k['code']}_taken", f"{k['code']} taken", "number"),
                    Column(f"{k['code']}_left", f"{k['code']} left", "number"),
                ]
            rows = []
            for r in data["rows"]:
                row = {"number": r["number"], "name": r["name"], "division": r["division"]}
                for code, c in r["leave"].items():
                    row |= {
                        f"{code}_granted": c["granted"],
                        f"{code}_taken": c["taken"] + c["pending"],
                        f"{code}_left": c["available"],
                    }
                rows.append(row)
            return exports.response(
                fmt,
                title=f"Leave balances {year}",
                subtitle="Taken includes leave waiting for approval",
                columns=columns,
                rows=rows,
                filename=f"leave-balances-{year}",
                user=request.user,
            )
        return Response(
            data
            | {
                "rows": [
                    r
                    | {
                        "leave": {
                            code: {k: f"{v:.1f}" for k, v in c.items()}
                            for code, c in r["leave"].items()
                        }
                    }
                    for r in data["rows"]
                ]
            }
        )
