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
