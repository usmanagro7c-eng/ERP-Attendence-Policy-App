import json
import frappe
from frappe import _
from frappe.utils import (
	add_days,
	cint,
	flt,
	formatdate,
	get_first_day,
	get_last_day,
	getdate,
	now_datetime,
	today,
)

from attendance_policy.tasks import (
	format_hhmm,
	get_employee_timing,
	get_exempt_employees,
	settings as get_settings,
)


def _month_bounds(month=None):
	month = getdate(month or today())
	return get_first_day(month), get_last_day(month)


def _period_key(start, end):
	return getdate(start).strftime("%Y-%m")


def _get_company(company=None):
	s = get_settings()
	return company or s.company or frappe.db.get_single_value("Global Defaults", "default_company")


def _company_abbr(company):
	return frappe.db.get_value("Company", company, "abbr") or (company or "CO")[:3].upper()


def _get_holiday_dates(employee, start, end):
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	hl = get_holiday_list_for_employee(employee, raise_exception=False)
	if not hl:
		# fallback to company default holiday list
		company = frappe.db.get_value("Employee", employee, "company")
		if company:
			hl = frappe.db.get_value("Company", company, "default_holiday_list")
	dates = set()
	if hl:
		rows = frappe.get_all(
			"Holiday",
			filters={"parent": hl, "holiday_date": ["between", [start, end]]},
			fields=["holiday_date", "weekly_off", "description"],
		)
		for r in rows:
			dates.add((getdate(r.holiday_date), cint(r.weekly_off), r.description or ""))
	return hl, dates


def _is_sunday_or_holiday(date, holiday_dates):
	d = getdate(date)
	if d.weekday() == 6:
		return True, "Sunday"
	for hd, weekly, desc in holiday_dates:
		if hd == d:
			return True, desc or ("Weekly Off" if weekly else "Holiday")
	return False, ""


def _leave_working_days(employee, leave, start, end, holiday_dates):
	"""Count leave days inside month excluding Sundays/official holidays."""
	from_date = max(getdate(leave.from_date), getdate(start))
	to_date = min(getdate(leave.to_date), getdate(end))
	if from_date > to_date:
		return 0.0, [], []

	worked = []
	excluded = []
	d = from_date
	while d <= to_date:
		is_excluded, reason = _is_sunday_or_holiday(d, holiday_dates)
		# For half-day leave on a specific date
		day_value = 1.0
		if cint(leave.half_day):
			hd = getdate(leave.half_day_date) if leave.half_day_date else None
			if hd:
				if d != hd:
					day_value = 1.0
				else:
					day_value = 0.5
			else:
				# half day without specific date: treat each day as 0.5? safer 0.5 total; but spread
				# If leave spans same day it's 0.5, else count 0.5 for start day only
				day_value = 0.5 if d == from_date else 1.0

		if is_excluded:
			excluded.append({"date": str(d), "reason": reason})
		else:
			worked.append({"date": str(d), "days": day_value})
		d = add_days(d, 1)

	total = sum(x["days"] for x in worked)
	# If half_day and no half_day_date and single day, ensure 0.5
	if cint(leave.half_day) and not leave.half_day_date and getdate(leave.from_date) == getdate(leave.to_date):
		total = 0.5
		worked = [{"date": str(getdate(leave.from_date)), "days": 0.5}] if worked else []
	return flt(total, 2), worked, excluded


def _get_employees(company, start, end):
	return frappe.get_all(
		"Employee",
		filters={"status": "Active", "company": company},
		fields=["name", "employee_name", "department", "designation", "company", "date_of_joining", "relieving_date", "holiday_list"],
		order_by="department asc, employee_name asc",
	)


def _employee_in_scope(emp, start, end):
	if emp.date_of_joining and getdate(emp.date_of_joining) > getdate(end):
		return False
	if emp.relieving_date and getdate(emp.relieving_date) < getdate(start):
		return False
	return True


def _get_leave_details(employee, start, end, holiday_dates):
    leaves = frappe.get_all(
        "Leave Application",
        filters={
            "employee": employee,
            "docstatus": 1,
            "status": "Approved",
            "from_date": ["<=", end],
            "to_date": [">=", start],
        },
        fields=["name", "leave_type", "from_date", "to_date", "half_day", "half_day_date", "total_leave_days", "description", "status"],
        order_by="from_date asc",
    )
    rows = []
    totals = {}
    total_days = 0.0
    for leave in leaves:
        days, worked, excluded = _leave_working_days(employee, leave, start, end, holiday_dates)
        totals[leave.leave_type] = flt(totals.get(leave.leave_type, 0.0) + days, 2)
        total_days = flt(total_days + days, 2)
        rows.append({
            "leave_application": leave.name,
            "leave_type": leave.leave_type,
            "from_date": str(leave.from_date),
            "to_date": str(leave.to_date),
            "working_days_counted": days,
            "excluded_days": excluded,
            "excluded_count": len(excluded),
            "status": leave.status,
            "reason": (leave.description or "").strip(),
            "half_day": cint(leave.half_day),
        })
    return rows, totals, flt(total_days, 2)


def _get_adjacent_holiday_leave_days(employee, start, end):
    # Detect adjacent holiday days that were counted as leave (Fix 1): leave ledger entries linked to Leave Application
    # We report them separately as evidence.
    rows = frappe.get_all(
        "Leave Ledger Entry",
        filters={
            "employee": employee,
            "transaction_type": "Leave Application",
            "from_date": ["<=", end],
            "to_date": [">=", start],
            "docstatus": 1,
        },
        fields=["name", "transaction_name as leave_application", "leaves", "from_date", "to_date"],
        order_by="from_date asc",
    )
    # Adjacent-holiday entries created by our code are negative and usually on holiday dates; we identify by description? No description.
    # Heuristic: entries whose from_date is outside the leave application range? Better: check Leave Application range.
    result = []
    for r in rows:
        if flt(r.leaves) >= 0:
            continue
        la = frappe.db.get_value("Leave Application", r.leave_application, ["from_date", "to_date", "leave_type"], as_dict=True)
        if not la:
            continue
        # if ledger entry lies outside leave range, it's an adjacent holiday counted
        if getdate(r.from_date) < getdate(la.from_date) or getdate(r.to_date) > getdate(la.to_date):
            result.append({
                "leave_ledger_entry": r.name,
                "leave_application": r.leave_application,
                "leave_type": la.leave_type,
                "from_date": str(r.from_date),
                "to_date": str(r.to_date),
                "days": abs(flt(r.leaves)),
            })
    return result


def _get_late_logs(employee, start, end):
    return frappe.get_all(
        "Late Arrival Log",
        filters={"employee": employee, "attendance_date": ["between", [start, end]]},
        fields=["name", "attendance_date", "attendance_status", "status", "arrival_time", "exit_time", "in_time_used", "out_time_used", "late_minutes", "grade", "deduction_days", "overtime_minutes", "overtime_offset_minutes", "net_overtime_minutes", "deduction_entry", "late_reason"],
        order_by="attendance_date asc",
    )


def _get_deductions(employee, start, end):
    return frappe.get_all(
        "Late Deduction Entry",
        filters={"employee": employee, "period_end": ["between", [start, end]]},
        fields=["name", "period_end", "late_days", "from_leave", "from_salary", "salary_amount", "leave_ledger_entry", "additional_salary", "included_periods"],
        order_by="period_end asc",
    )


def _get_checkins(employee, start, end):
    from datetime import datetime, time as dtime
    return frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "time": ["between", [datetime.combine(getdate(start), dtime.min), datetime.combine(getdate(end), dtime.max)]]},
        fields=["name", "time", "log_type", "device_id", "skip_auto_attendance"],
        order_by="time asc",
    )


def _get_leave_balance(employee, leave_type, date):
    if not leave_type:
        return 0.0
    try:
        from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
        return flt(get_leave_balance_on(employee, leave_type, date))
    except Exception:
        return 0.0


def _sum_minutes_to_hhmm(minutes):
    minutes = cint(minutes)
    sign = "-" if minutes < 0 else ""
    m = abs(minutes)
    return f"{sign}{m // 60:02d}:{m % 60:02d}"


def _fmt_hours(minutes):
    return _sum_minutes_to_hhmm(minutes) if minutes not in (None, "") else ""


def collect_monthly_report(company, start, end):
    s = get_settings()
    company = _get_company(company)
    start, end = getdate(start), getdate(end)
    employees = [e for e in _get_employees(company, start, end) if _employee_in_scope(e, start, end)]

    summary_rows = []
    leave_detail = []
    late_proof = []
    overtime_proof = []
    daily_rows = []
    raw_checkins = []
    rules_rows = []

    totals = {
        "employees": 0,
        "leave_days": 0.0,
        "absent_days": 0,
        "late_days": 0,
        "late_minutes": 0,
        "waived_overtime_days": 0,
        "leave_deduction_days": 0.0,
        "salary_deduction_days": 0.0,
        "salary_deduction_amount": 0.0,
        "net_overtime_minutes": 0,
        "required_minutes": 0,
        "worked_minutes": 0,
    }

    for emp in employees:
        hl, holiday_dates = _get_holiday_dates(emp.name, start, end)
        timing = get_employee_timing(emp.name, s)
        leave_rows, leave_totals, leave_days = _get_leave_details(emp.name, start, end, holiday_dates)
        adj_rows = _get_adjacent_holiday_leave_days(emp.name, start, end)
        logs = _get_late_logs(emp.name, start, end)
        deds = _get_deductions(emp.name, start, end)
        checkins = _get_checkins(emp.name, start, end)

        absent_days = sum(1 for l in logs if l.attendance_status == "Absent")
        late_days = sum(1 for l in logs if l.attendance_status == "Late")
        waived_days = sum(1 for l in logs if l.attendance_status == "Covered by Overtime")
        late_minutes = sum(cint(l.late_minutes or 0) for l in logs if l.attendance_status == "Late")
        net_ot = sum(cint(l.net_overtime_minutes or 0) for l in logs)
        leave_ded = flt(sum(flt(d.from_leave or 0) for d in deds), 4)
        salary_ded_days = flt(sum(flt(d.from_salary or 0) for d in deds), 4)
        salary_ded_amt = flt(sum(flt(d.salary_amount or 0) for d in deds), 2)

        opening = _get_leave_balance(emp.name, s.casual_leave_type, add_days(start, -1))
        closing = _get_leave_balance(emp.name, s.casual_leave_type, end)

        required_minutes = 0
        worked_minutes = 0
        missing_out_days = 0
        for l in logs:
            status = l.attendance_status
            in_t = l.in_time_used
            out_t = l.out_time_used
            arr = l.arrival_time
            ex = l.exit_time
            if status in ("On Time", "Late", "Covered by Overtime", "Absent") and in_t and out_t:
                in_min = (int(in_t.total_seconds()) // 60) if hasattr(in_t, "total_seconds") else (in_t.hour*60+in_t.minute)
                out_min = (int(out_t.total_seconds()) // 60) if hasattr(out_t, "total_seconds") else (out_t.hour*60+out_t.minute)
                req = out_min - in_min
                if req >= 0:
                    required_minutes += req
            if status in ("On Time", "Late", "Covered by Overtime", "Absent") and arr and ex:
                a_min = (int(arr.total_seconds()) // 60) if hasattr(arr, "total_seconds") else (arr.hour*60+arr.minute)
                e_min = (int(ex.total_seconds()) // 60) if hasattr(ex, "total_seconds") else (ex.hour*60+ex.minute)
                w = e_min - a_min
                if w >= 0:
                    worked_minutes += w
            if status in ("On Time", "Late", "Covered by Overtime") and arr and not ex:
                missing_out_days += 1
        shortfall_minutes = required_minutes - worked_minutes
        hours_pct = flt((worked_minutes / required_minutes) * 100, 2) if required_minutes > 0 else 0

        row = {
            "employee": emp.name,
            "employee_name": emp.employee_name,
            "department": emp.department,
            "designation": emp.designation,
            "leave_days_excl_holidays": flt(leave_days, 2),
            "leave_breakdown": leave_totals,
            "adjacent_holiday_leave_days": flt(sum(flt(r["days"]) for r in adj_rows), 2),
            "absent_days": absent_days,
            "grade1_days": sum(1 for l in logs if l.attendance_status == "Late" and l.grade == "Grade 1"),
            "grade2_days": sum(1 for l in logs if l.attendance_status == "Late" and l.grade == "Grade 2"),
            "grade3_days": sum(1 for l in logs if l.attendance_status == "Late" and l.grade == "Grade 3"),
            "late_days": late_days,
            "late_minutes": late_minutes,
            "late_minutes_hhmm": _sum_minutes_to_hhmm(late_minutes),
            "waived_overtime_days": waived_days,
            "leave_deduction_days": leave_ded,
            "salary_deduction_days": salary_ded_days,
            "salary_deduction_amount": salary_ded_amt,
            "net_overtime_minutes": net_ot,
            "net_overtime_hours": flt(net_ot / 60.0, 2),
            "required_minutes": required_minutes,
            "worked_minutes": worked_minutes,
            "shortfall_minutes": shortfall_minutes,
            "required_hours": _fmt_hours(required_minutes),
            "worked_hours": _fmt_hours(worked_minutes),
            "shortfall_hours": _fmt_hours(shortfall_minutes),
            "hours_completion_pct": hours_pct,
            "missing_out_days": missing_out_days,
            "opening_casual_leave_balance": flt(opening, 2),
            "closing_casual_leave_balance": flt(closing, 2),
        }
        summary_rows.append(row)

        totals["employees"] += 1
        totals["leave_days"] = flt(totals["leave_days"] + row["leave_days_excl_holidays"], 2)
        totals["absent_days"] += absent_days
        totals["late_days"] += late_days
        totals["late_minutes"] += late_minutes
        totals["waived_overtime_days"] += waived_days
        totals["leave_deduction_days"] = flt(totals["leave_deduction_days"] + leave_ded, 4)
        totals["salary_deduction_days"] = flt(totals["salary_deduction_days"] + salary_ded_days, 4)
        totals["salary_deduction_amount"] = flt(totals["salary_deduction_amount"] + salary_ded_amt, 2)
        totals["net_overtime_minutes"] += net_ot
        totals["required_minutes"] += required_minutes
        totals["worked_minutes"] += worked_minutes

        for lr in leave_rows:
            leave_detail.append({"employee": emp.name, "employee_name": emp.employee_name, **lr, "adjacent_holiday_counted": 0})
        for ar in adj_rows:
            leave_detail.append({
                "employee": emp.name, "employee_name": emp.employee_name,
                "leave_application": ar["leave_application"], "leave_type": ar.get("leave_type"),
                "from_date": ar["from_date"], "to_date": ar["to_date"], "working_days_counted": ar["days"],
                "excluded_days": [], "excluded_count": 0, "status": "Approved", "reason": "Adjacent holiday counted by policy",
                "half_day": 0, "adjacent_holiday_counted": 1, "leave_ledger_entry": ar["leave_ledger_entry"],
            })

        for l in logs:
            # find linked settlement docs via deduction entry
            lle = addl = None
            if l.deduction_entry:
                lle = frappe.db.get_value("Late Deduction Entry", l.deduction_entry, "leave_ledger_entry")
                addl = frappe.db.get_value("Late Deduction Entry", l.deduction_entry, "additional_salary")
            status = l.attendance_status
            if status == "Covered by Overtime":
                settled = "Waived by Overtime"
            elif lle:
                settled = "Deducted (Leave)"
            elif addl:
                settled = "Deducted (Salary)"
            elif status == "Late":
                settled = "Settlement Pending"
            else:
                settled = "Not Applicable"

            raw_late = cint(l.late_minutes or 0)
            ot = cint(l.overtime_minutes or 0)
            offset = cint(l.overtime_offset_minutes or 0)
            effective_late = max(0, raw_late - ot) if raw_late > 0 else 0
            missing_checkout = bool(status in ("On Time", "Late", "Covered by Overtime") and l.arrival_time and not l.exit_time)
            auto_checkout = bool(l.exit_time and str(l.exit_time).startswith("23:59"))
            row_common = {
                "employee": emp.name, "employee_name": emp.employee_name,
                "date": str(l.attendance_date),
                "in_time_rule": format_hhmm(l.in_time_used),
                "out_time_rule": format_hhmm(l.out_time_used),
                "first_checkin": format_hhmm(l.arrival_time),
                "last_checkout": format_hhmm(l.exit_time),
                "late_minutes": raw_late,
                "overtime_minutes": ot,
                "ot_offset_minutes": offset,
                "effective_late_minutes": effective_late,
                "grade": "" if status == "Covered by Overtime" else (l.grade or ""),
                "deduction_fraction": flt(l.deduction_days or 0),
                "covered_by_overtime": "Yes" if status == "Covered by Overtime" else "No",
                "settlement": settled,
                "daily_log": l.name,
                "deduction_entry": l.deduction_entry,
                "leave_ledger_entry": lle,
                "additional_salary": addl,
                "attendance_status": status,
                "missing_checkout": "Yes" if missing_checkout else "No",
                "auto_checkout_2359": "Yes" if auto_checkout else "No",
                "late_reason": (l.get("late_reason") or "").strip(),
            }
            # daily sheet keeps all days
            daily_rows.append(row_common)
            # proof sheet: exclude pure On Time rows (keep late/covered/absent/exempt/on leave)
            if status != "On Time":
                late_proof.append(row_common)
            if ot > 0 or status == "Covered by Overtime":
                overtime_proof.append({
                    "employee": emp.name, "employee_name": emp.employee_name,
                    "date": str(l.attendance_date),
                    "out_time_rule": format_hhmm(l.out_time_used),
                    "overtime_until": format_hhmm(timing.get("overtime_until")),
                    "last_out": format_hhmm(l.exit_time),
                    "overtime_minutes": ot,
                    "offset_minutes": offset,
                    "net_overtime_minutes": cint(l.net_overtime_minutes or 0),
                    "effective_late_minutes": effective_late,
                    "missing_checkout": "Yes" if missing_checkout else "No",
                    "auto_checkout_2359": "Yes" if auto_checkout else "No",
                    "daily_log": l.name,
                })

        for c in checkins:
            raw_checkins.append({
                "employee": emp.name, "employee_name": emp.employee_name,
                "checkin": c.name, "time": str(c.time), "log_type": c.log_type,
                "device_id": c.device_id or "", "skip_auto_attendance": cint(c.skip_auto_attendance),
            })

        rules_rows.append({
            "employee": emp.name,
            "employee_name": emp.employee_name,
            "holiday_list": hl or "",
            "office_in_time": format_hhmm(timing.get("office_in_time")),
            "office_out_time": format_hhmm(timing.get("office_out_time")),
            "in_time_used": format_hhmm(timing.get("in_time")),
            "out_time_used": format_hhmm(timing.get("out_time")),
            "overtime_allowed": "Yes" if timing.get("overtime_allowed") else "No",
            "overtime_until": format_hhmm(timing.get("overtime_until")) if timing.get("overtime_until") else "",
            "source": timing.get("source"),
        })

    totals["total_late_minutes_hhmm"] = _sum_minutes_to_hhmm(totals["late_minutes"])
    totals["total_net_overtime_hours"] = flt(totals["net_overtime_minutes"] / 60.0, 2)
    totals["total_required_hours"] = _fmt_hours(totals["required_minutes"])
    totals["total_worked_hours"] = _fmt_hours(totals["worked_minutes"])
    totals["total_shortfall_hours"] = _fmt_hours(totals["required_minutes"] - totals["worked_minutes"])
    totals["hours_completion_pct"] = flt((totals["worked_minutes"] / totals["required_minutes"]) * 100, 2) if totals["required_minutes"] > 0 else 0

    return {
        "company": company,
        "start": str(start),
        "end": str(end),
        "period_key": _period_key(start, end),
        "settings": {
            "arrival_cutoff": str(s.arrival_cutoff or ""),
            "default_out_time": str(getattr(s, "default_out_time", "") or ""),
            "grade1_end": str(s.grade1_end or ""),
            "grade2_end": str(s.grade2_end or ""),
            "second_half_cutoff": str(s.second_half_cutoff or ""),
            "grade1_deduction": flt(s.grade1_deduction),
            "grade2_deduction": flt(s.grade2_deduction),
            "grade3_deduction": flt(s.grade3_deduction),
            "full_day_deduction": flt(s.full_day_deduction),
            "salary_days_divisor": cint(s.salary_days_divisor),
            "casual_leave_type": s.casual_leave_type,
        },
        "totals": totals,
        "summary_rows": summary_rows,
        "leave_detail": leave_detail,
        "late_proof": late_proof,
        "overtime_proof": overtime_proof,
        "daily_rows": daily_rows,
        "raw_checkins": raw_checkins,
        "rules_rows": rules_rows,
    }


def verify_report(data):
    """Cross-check totals against detail rows. Return (status, message)."""
    issues = []
    s = data.get("summary_rows") or []
    totals = data.get("totals") or {}

    sum_late = sum(cint(r.get("late_days")) for r in s)
    sum_absent = sum(cint(r.get("absent_days")) for r in s)
    sum_leave = flt(sum(flt(r.get("leave_days_excl_holidays")) for r in s), 2)
    sum_leave_ded = flt(sum(flt(r.get("leave_deduction_days")) for r in s), 4)
    sum_salary_ded = flt(sum(flt(r.get("salary_deduction_days")) for r in s), 4)
    sum_salary_amt = flt(sum(flt(r.get("salary_deduction_amount")) for r in s), 2)
    sum_net_ot = sum(cint(r.get("net_overtime_minutes")) for r in s)
    sum_late_min = sum(cint(r.get("late_minutes")) for r in s)

    checks = [
        ("Late days", totals.get("late_days"), sum_late),
        ("Absent days", totals.get("absent_days"), sum_absent),
        ("Leave days", totals.get("leave_days"), sum_leave),
        ("Leave deduction days", totals.get("leave_deduction_days"), sum_leave_ded),
        ("Salary deduction days", totals.get("salary_deduction_days"), sum_salary_ded),
        ("Salary deduction amount", totals.get("salary_deduction_amount"), sum_salary_amt),
        ("Net overtime minutes", totals.get("net_overtime_minutes"), sum_net_ot),
        ("Late minutes", totals.get("late_minutes"), sum_late_min),
    ]
    for label, a, b in checks:
        if flt(a) != flt(b):
            issues.append(f"{label}: summary={a} detail={b}")

    # proof row count consistency (informational)
    late_proof = data.get("late_proof") or []
    late_proof_late = sum(1 for r in late_proof if r.get("attendance_status") == "Late")
    if late_proof_late != cint(totals.get("late_days")):
        issues.append(f"Late proof rows={late_proof_late} summary late days={totals.get('late_days')}")

    if issues:
        return "Mismatch", "Verification mismatch: " + "; ".join(issues)
    return "Matched", "All summary totals match detail evidence."


def _build_excel(data):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)

    def add_sheet(title, headers, rows):
        ws = wb.create_sheet(title[:31])
        ws.append(headers)
        for c in ws[1]:
            c.fill = PatternFill("solid", fgColor="1F4E78")
            c.font = Font(bold=True, color="FFFFFF")
            c.alignment = Alignment(horizontal="center", wrap_text=True)
        for row in rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, start=1):
            max_len = len(str(h))
            for col in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                for cell in col:
                    if cell.value is not None:
                        max_len = max(max_len, min(len(str(cell.value)), 60))
            ws.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 45)
        return ws

    # Summary
    headers = ["Employee", "Name", "Department", "Leave Days (Excl Sun/Holiday)", "Casual", "Sick", "Annual", "Other Leaves", "Adjacent Holiday Leave Days", "Absent Days", "Late G1", "Late G2", "Late G3", "Late Days", "Late Minutes", "Late HH:MM", "Waived by OT Days", "Leave Deduction Days", "Salary Deduction Days", "Salary Deduction Amount", "Net OT Minutes", "Net OT Hours", "Required Hours", "Worked Hours", "Short/Extra Hours", "Hours %", "Missing OUT Days", "Opening Casual Balance", "Closing Casual Balance"]
    rows = []
    for r in data["summary_rows"]:
        lb = r.get("leave_breakdown") or {}
        casual = flt(lb.get("Casual Leave", lb.get("Casual", 0)))
        sick = flt(lb.get("Sick Leave", lb.get("Sick", 0)))
        annual = flt(lb.get("Annual Leave", lb.get("Annual", 0)))
        other = flt(sum(v for k, v in lb.items() if k not in ("Casual Leave", "Casual", "Sick Leave", "Sick", "Annual Leave", "Annual")), 2)
        rows.append([r["employee"], r["employee_name"], r.get("department"), r["leave_days_excl_holidays"], casual, sick, annual, other, r["adjacent_holiday_leave_days"], r["absent_days"], r["grade1_days"], r["grade2_days"], r["grade3_days"], r["late_days"], r["late_minutes"], r["late_minutes_hhmm"], r["waived_overtime_days"], r["leave_deduction_days"], r["salary_deduction_days"], r["salary_deduction_amount"], r["net_overtime_minutes"], r["net_overtime_hours"], r.get("required_hours"), r.get("worked_hours"), r.get("shortfall_hours"), r.get("hours_completion_pct"), r.get("missing_out_days"), r["opening_casual_leave_balance"], r["closing_casual_leave_balance"]])
    t = data["totals"]
    rows.append(["TOTAL", "", "", t["leave_days"], "", "", "", "", "", t["absent_days"], "", "", "", t["late_days"], t["late_minutes"], t["total_late_minutes_hhmm"], t["waived_overtime_days"], t["leave_deduction_days"], t["salary_deduction_days"], t["salary_deduction_amount"], t["net_overtime_minutes"], t["total_net_overtime_hours"], t.get("total_required_hours"), t.get("total_worked_hours"), t.get("total_shortfall_hours"), t.get("hours_completion_pct"), "", "", ""])
    ws = add_sheet("Summary", headers, rows)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    # Leave Detail
    add_sheet("Leave Detail", ["Employee", "Name", "Leave Application", "Leave Type", "From", "To", "Working Days Counted", "Holidays/Sundays Excluded", "Excluded Count", "Status", "Reason", "Half Day", "Adjacent Holiday Counted", "Leave Ledger Entry"],
        [[r["employee"], r["employee_name"], r.get("leave_application"), r.get("leave_type"), r.get("from_date"), r.get("to_date"), r.get("working_days_counted"), ", ".join(x["date"]+"("+x["reason"]+")" for x in (r.get("excluded_days") or [])), r.get("excluded_count"), r.get("status"), r.get("reason"), r.get("half_day"), r.get("adjacent_holiday_counted"), r.get("leave_ledger_entry")] for r in data["leave_detail"]])

    # Daily Attendance (all days)
    add_sheet("Daily Attendance", ["Employee", "Name", "Date", "In Time Rule", "Out Time Rule", "First Check-in", "Last Check-out", "Raw Late Min", "OT Min", "OT Offset", "Effective Late Min", "Adjusted Grade", "Deduction", "Status", "Missing Checkout", "Auto Checkout 23:59", "Late Reason", "Daily Log"],
        [[r["employee"], r["employee_name"], r["date"], r["in_time_rule"], r.get("out_time_rule",""), r["first_checkin"], r["last_checkout"], r["late_minutes"], r.get("overtime_minutes",0), r.get("ot_offset_minutes",0), r.get("effective_late_minutes",0), r["grade"], r["deduction_fraction"], r["attendance_status"], r.get("missing_checkout","No"), r.get("auto_checkout_2359","No"), r.get("late_reason",""), r["daily_log"]] for r in data.get("daily_rows", [])])

    # Late & Deduction Proof (relevant rows only; excludes On Time)
    add_sheet("Late & Deduction Proof", ["Employee", "Name", "Date", "In Time Rule", "First Check-in", "Last Check-out", "Raw Late Min", "OT Min", "OT Offset", "Effective Late Min", "Adjusted Grade", "Deduction Fraction", "Covered by OT", "How Settled", "Missing Checkout", "Auto Checkout 23:59", "Late Reason", "Daily Log", "Deduction Entry", "Leave Ledger Entry", "Additional Salary", "Attendance Status"],
        [[r["employee"], r["employee_name"], r["date"], r["in_time_rule"], r["first_checkin"], r["last_checkout"], r["late_minutes"], r.get("overtime_minutes",0), r.get("ot_offset_minutes",0), r.get("effective_late_minutes",0), r["grade"], r["deduction_fraction"], r["covered_by_overtime"], r["settlement"], r.get("missing_checkout","No"), r.get("auto_checkout_2359","No"), r.get("late_reason",""), r["daily_log"], r["deduction_entry"], r["leave_ledger_entry"], r["additional_salary"], r["attendance_status"]] for r in data["late_proof"]])

    # Overtime Proof
    add_sheet("Overtime Proof", ["Employee", "Name", "Date", "Out Time Rule", "Overtime Until", "Last Out", "Overtime Minutes", "Offset Minutes", "Net Overtime Minutes", "Effective Late Min", "Missing Checkout", "Auto Checkout 23:59", "Daily Log"],
        [[r["employee"], r["employee_name"], r["date"], r["out_time_rule"], r["overtime_until"], r["last_out"], r["overtime_minutes"], r["offset_minutes"], r["net_overtime_minutes"], r.get("effective_late_minutes",0), r.get("missing_checkout","No"), r.get("auto_checkout_2359","No"), r["daily_log"]] for r in data["overtime_proof"]])

    # Raw Check-ins
    add_sheet("Raw Check-ins", ["Employee", "Name", "Checkin ID", "Time", "Log Type", "Device/Source", "Skip Auto Attendance"],
        [[r["employee"], r["employee_name"], r["checkin"], r["time"], r["log_type"], r["device_id"], r["skip_auto_attendance"]] for r in data["raw_checkins"]])

    # Rules Used
    add_sheet("Rules Used", ["Employee", "Name", "Holiday List", "Office IN", "Office OUT", "Late/Deduction IN Used", "OUT Used", "Overtime Allowed", "Overtime Until", "Timing Source"],
        [[r["employee"], r["employee_name"], r["holiday_list"], r.get("office_in_time",""), r.get("office_out_time",""), r["in_time_used"], r["out_time_used"], r["overtime_allowed"], r["overtime_until"], r["source"]] for r in data["rules_rows"]])
    # append global settings on a second block
    ws = wb["Rules Used"]
    ws.append([])
    ws.append(["Global Setting", "Value"])
    for k,v in data["settings"].items():
        ws.append([k, v])

    # Verification
    v_status, v_msg = verify_report(data)
    add_sheet("Verification", ["Check", "Value"], [["Status", v_status], ["Message", v_msg], ["Generated On", str(now_datetime())]])

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue(), v_status, v_msg


def _build_pdf(data, verification_status, verification_message):
    from frappe.utils.pdf import get_pdf

    company = frappe.db.get_value("Company", data["company"], "company_name") or data["company"]
    rows = data["summary_rows"]
    totals = data["totals"]

    def esc(v):
        return frappe.utils.escape_html(str(v if v is not None else ""))

    # summary table
    summary_rows_html = ""
    for r in rows:
        summary_rows_html += f"""<tr>
<td>{esc(r['employee_name'])}</td><td>{esc(r.get('department') or '')}</td>
<td style='text-align:right'>{r['leave_days_excl_holidays']}</td>
<td style='text-align:right'>{r['absent_days']}</td>
<td style='text-align:right'>{r['late_days']}</td>
<td style='text-align:right'>{esc(r['late_minutes_hhmm'])}</td>
<td style='text-align:right'>{r['waived_overtime_days']}</td>
<td style='text-align:right'>{r['leave_deduction_days']}</td>
<td style='text-align:right'>{r['salary_deduction_days']}</td>
<td style='text-align:right'>{r['salary_deduction_amount']}</td>
<td style='text-align:right'>{r['net_overtime_hours']}</td>
</tr>"""
    summary_rows_html += f"""<tr style='font-weight:bold;background:#f3f4f6;'>
<td colspan='2'>TOTAL</td>
<td style='text-align:right'>{totals['leave_days']}</td>
<td style='text-align:right'>{totals['absent_days']}</td>
<td style='text-align:right'>{totals['late_days']}</td>
<td style='text-align:right'>{esc(totals['total_late_minutes_hhmm'])}</td>
<td style='text-align:right'>{totals['waived_overtime_days']}</td>
<td style='text-align:right'>{totals['leave_deduction_days']}</td>
<td style='text-align:right'>{totals['salary_deduction_days']}</td>
<td style='text-align:right'>{totals['salary_deduction_amount']}</td>
<td style='text-align:right'>{totals['total_net_overtime_hours']}</td>
</tr>"""

    # per employee evidence sections
    detail_by_emp = {}
    for r in data["late_proof"]:
        detail_by_emp.setdefault(r["employee"], []).append(r)
    leave_by_emp = {}
    for r in data["leave_detail"]:
        leave_by_emp.setdefault(r["employee"], []).append(r)

    sections = ""
    for r in rows:
        proofs = detail_by_emp.get(r["employee"], [])
        leaves = leave_by_emp.get(r["employee"], [])
        proof_html = ""
        for p in proofs:
            proof_html += f"<tr><td>{esc(p['date'])}</td><td>{esc(p['in_time_rule'])}</td><td>{esc(p['first_checkin'])}</td><td>{esc(p['last_checkout'])}</td><td style='text-align:right'>{p['late_minutes']}</td><td style='text-align:right'>{p.get('ot_offset_minutes',0)}</td><td style='text-align:right'>{p.get('effective_late_minutes',p['late_minutes'])}</td><td>{esc(p['grade'])}</td><td style='text-align:right'>{p['deduction_fraction']}</td><td>{esc(p['covered_by_overtime'])}</td><td>{esc(p['settlement'])}</td><td>{esc(p.get('leave_ledger_entry') or '')}</td><td>{esc(p.get('additional_salary') or '')}</td></tr>"
        if not proof_html:
            proof_html = "<tr><td colspan='13' style='text-align:center;color:#666'>No late/attendance proof rows</td></tr>"
        leave_html = ""
        for l in leaves:
            leave_html += f"<tr><td>{esc(l.get('leave_application'))}</td><td>{esc(l.get('leave_type'))}</td><td>{esc(l.get('from_date'))}</td><td>{esc(l.get('to_date'))}</td><td style='text-align:right'>{l.get('working_days_counted')}</td><td>{esc(l.get('excluded_count'))}</td><td>{esc(l.get('status'))}</td></tr>"
        if not leave_html:
            leave_html = "<tr><td colspan='7' style='text-align:center;color:#666'>No leave applications</td></tr>"
        sections += f"""
<div style='page-break-before: always;'>
  <h3 style='margin-bottom:4px'>{esc(r['employee_name'])} ({esc(r['employee'])})</h3>
  <div style='font-size:11px;color:#444;margin-bottom:6px'>Department: {esc(r.get('department') or '')} | Opening Casual Balance: {r['opening_casual_leave_balance']} | Closing Casual Balance: {r['closing_casual_leave_balance']}</div>
  <table class='t'><tr><th>Leave Days</th><th>Absent</th><th>Late Days</th><th>Late (HH:MM)</th><th>Waived OT</th><th>Leave Deduction</th><th>Salary Deduction (Days)</th><th>Salary Amount</th><th>Net OT Hours</th></tr>
  <tr><td>{r['leave_days_excl_holidays']}</td><td>{r['absent_days']}</td><td>{r['late_days']}</td><td>{esc(r['late_minutes_hhmm'])}</td><td>{r['waived_overtime_days']}</td><td>{r['leave_deduction_days']}</td><td>{r['salary_deduction_days']}</td><td>{r['salary_deduction_amount']}</td><td>{r['net_overtime_hours']}</td></tr></table>
  <h4>Leave Detail</h4>
  <table class='t'><tr><th>Leave App</th><th>Type</th><th>From</th><th>To</th><th>Working Days</th><th>Excluded</th><th>Status</th></tr>{leave_html}</table>
  <h4>Late & Deduction Proof</h4>
  <table class='t'><tr><th>Date</th><th>In Rule</th><th>Check-in</th><th>Check-out</th><th>Late Min</th><th>OT Offset</th><th>Effective Late</th><th>Grade</th><th>Deduction</th><th>OT Waived</th><th>Settled</th><th>LLE</th><th>Additional Salary</th></tr>{proof_html}</table>
</div>"""

    warn = ""
    if verification_status != "Matched":
        warn = f"<div style='padding:8px;background:#fee2e2;border:1px solid #ef4444;color:#991b1b;margin:8px 0'><b>Verification Warning:</b> {esc(verification_message)}</div>"

    html = f"""
<style>
body {{ font-family: Arial, sans-serif; font-size: 10px; color: #111; }}
h2,h3,h4 {{ margin: 6px 0; }}
.meta {{ color:#444; margin-bottom:8px; }}
.t {{ width:100%; border-collapse: collapse; margin-bottom:8px; }}
.t th,.t td {{ border:1px solid #ccc; padding:3px 4px; vertical-align:top; }}
.t th {{ background:#1f4e78; color:#fff; }}
</style>
<h2>Monthly Attendance Report</h2>
<div class='meta'>
  <div><b>Company:</b> {esc(company)} &nbsp; <b>Period:</b> {esc(data['start'])} to {esc(data['end'])}</div>
  <div><b>Generated On:</b> {esc(now_datetime())} &nbsp; <b>Generated By:</b> {esc(frappe.session.user)}</div>
</div>
{warn}
<h3>Company Summary</h3>
<table class='t'>
<tr><th>Employee</th><th>Department</th><th>Leave Days</th><th>Absent</th><th>Late Days</th><th>Late HH:MM</th><th>Waived OT</th><th>Leave Deduction</th><th>Salary Deduction</th><th>Salary Amount</th><th>Net OT Hrs</th></tr>
{summary_rows_html}
</table>
{sections}
"""
    return get_pdf(html)


def _notify_hr(report_name, company, period_key, verification_status, verification_message):
    subject = _(f"Monthly Attendance Report Generated - {company} - {period_key}")
    msg = _(f"Monthly Attendance Report {report_name} for {company} ({period_key}) is ready.")
    if verification_status != "Matched":
        msg += " " + _("Warning: {0}").format(verification_message)
    users = frappe.get_all("Has Role", filters={"role": "HR Manager", "parenttype": "User"}, pluck="parent")
    for user in set(users):
        if not frappe.db.get_value("User", user, "enabled"):
            continue
        try:
            frappe.get_doc({
                "doctype": "Notification Log",
                "for_user": user,
                "type": "Alert",
                "document_type": "Monthly Attendance Report",
                "document_name": report_name,
                "subject": subject,
                "email_content": msg,
            }).insert(ignore_permissions=True)
        except Exception:
            pass


def _email_report(doc, excel_bytes, pdf_bytes, filename_base, verification_status, verification_message):
    s = get_settings()
    recipients = [r.strip() for r in (s.report_recipients or "").replace("\n", ",").split(",") if r.strip()]
    if not recipients:
        return
    message = f"<p>Monthly Attendance Report for <b>{frappe.utils.escape_html(doc.company)}</b> ({doc.period_key}) is attached.</p>"
    if verification_status != "Matched":
        message += f"<p style='color:#b91c1c'><b>Verification Warning:</b> {frappe.utils.escape_html(verification_message)}</p>"
    message += f"<p><a href='{frappe.utils.get_url_to_form('Monthly Attendance Report', doc.name)}'>Open report</a></p>"
    frappe.sendmail(
        recipients=recipients,
        subject=f"Monthly Attendance Report - {doc.company} - {doc.period_key}",
        message=message,
        attachments=[
            {"fname": filename_base + ".xlsx", "fcontent": excel_bytes},
            {"fname": filename_base + ".pdf", "fcontent": pdf_bytes},
        ],
        reference_doctype="Monthly Attendance Report",
        reference_name=doc.name,
    )


@frappe.whitelist()
def generate_monthly_attendance_report(month=None, company=None, force=0, generated_by=None, lock=0):
    frappe.only_for(["HR Manager", "System Manager"])
    s = get_settings()
    company = _get_company(company)
    start, end = _month_bounds(month)
    period_key = _period_key(start, end)
    force = cint(force)
    lock = cint(lock)

    existing_name = frappe.db.get_value("Monthly Attendance Report", {"company": company, "period_key": period_key, "status": ["!=", "Locked"]}, "name")
    locked_name = frappe.db.get_value("Monthly Attendance Report", {"company": company, "period_key": period_key, "status": "Locked"}, "name")

    version_no = 1
    previous_report = None
    if existing_name:
        doc = frappe.get_doc("Monthly Attendance Report", existing_name)
        version_no = cint(doc.version_no) or 1
    elif locked_name:
        if not force:
            # return existing locked
            return {"name": locked_name, "status": "Locked", "message": "Report already locked. Use Regenerate to create a new version."}
        old = frappe.get_doc("Monthly Attendance Report", locked_name)
        version_no = cint(old.version_no) + 1
        previous_report = old.name
        doc = frappe.new_doc("Monthly Attendance Report")
    else:
        doc = frappe.new_doc("Monthly Attendance Report")

    data = collect_monthly_report(company, start, end)
    excel_bytes, verification_status, verification_message = _build_excel(data)
    pdf_bytes = _build_pdf(data, verification_status, verification_message)

    totals = data["totals"]
    doc.company = company
    doc.company_abbr = _company_abbr(company)
    doc.period_key = period_key
    doc.month_start = start
    doc.month_end = end
    doc.status = "Locked" if lock else "Generated"
    doc.version_no = version_no
    doc.previous_report = previous_report
    doc.generated_on = now_datetime()
    doc.generated_by = generated_by or frappe.session.user
    doc.total_employees = totals["employees"]
    doc.total_late_days = totals["late_days"]
    doc.total_absent_days = totals["absent_days"]
    doc.total_leave_days = totals["leave_days"]
    doc.total_late_minutes = totals["late_minutes"]
    doc.total_waived_overtime_days = totals["waived_overtime_days"]
    doc.total_leave_deduction_days = totals["leave_deduction_days"]
    doc.total_salary_deduction_days = totals["salary_deduction_days"]
    doc.total_salary_deduction_amount = totals["salary_deduction_amount"]
    doc.total_net_overtime_minutes = totals["net_overtime_minutes"]
    doc.verification_status = verification_status
    doc.verification_message = verification_message
    doc.summary_json = json.dumps(data, default=str)
    doc.save(ignore_permissions=True)
    frappe.db.commit()

    filename_base = f"Monthly_Attendance_Report_{_company_abbr(company)}_{period_key}_v{doc.version_no}"
    from frappe.utils.file_manager import save_file
    x = save_file(filename_base + ".xlsx", excel_bytes, "Monthly Attendance Report", doc.name, is_private=1)
    p = save_file(filename_base + ".pdf", pdf_bytes, "Monthly Attendance Report", doc.name, is_private=1)
    doc.db_set("excel_file", x.file_url)
    doc.db_set("pdf_file", p.file_url)

    _email_report(doc, excel_bytes, pdf_bytes, filename_base, verification_status, verification_message)
    _notify_hr(doc.name, company, period_key, verification_status, verification_message)
    frappe.db.commit()
    return {"name": doc.name, "status": doc.status, "verification_status": verification_status, "verification_message": verification_message, "excel_file": doc.excel_file, "pdf_file": doc.pdf_file}


@frappe.whitelist()
def lock_monthly_attendance_report(name):
    frappe.only_for(["HR Manager", "System Manager"])
    doc = frappe.get_doc("Monthly Attendance Report", name)
    doc.status = "Locked"
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    return {"name": doc.name, "status": doc.status}


def scheduled_monthly_report_job(date=None):
    """Run on last day of month after month-end deduction job."""
    d = getdate(date or today())
    if d != get_last_day(d):
        return
    company = _get_company()
    if not company:
        return
    try:
        generate_monthly_attendance_report(month=d, company=company, force=0, generated_by="Scheduler")
    except Exception:
        frappe.log_error(title="Monthly attendance report generation failed")

