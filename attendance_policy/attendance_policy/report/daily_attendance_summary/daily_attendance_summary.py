import frappe
from frappe import _
from frappe.utils import getdate, today
from datetime import datetime, time as dtime

from attendance_policy.tasks import format_hhmm, get_exempt_employees, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	date = getdate(filters.get("date") or filters.get("from_date") or today())
	s = settings()
	exempt = get_exempt_employees(s)

	conditions = ["l.attendance_date = %(date)s"]
	values = {"date": date}

	if filters.get("company"):
		conditions.append("e.company = %(company)s")
		values["company"] = filters.company
	elif getattr(s, "company", None):
		conditions.append("(e.company = %(company)s or e.company is null or e.company = '')")
		values["company"] = s.company
	if filters.get("department"):
		conditions.append("e.department = %(department)s")
		values["department"] = filters.department
	if filters.get("employee"):
		conditions.append("l.employee = %(employee)s")
		values["employee"] = filters.employee
	if filters.get("status"):
		conditions.append("l.attendance_status = %(status)s")
		values["status"] = filters.status

	where = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""
		select
			l.employee,
			l.employee_name,
			e.department,
			l.in_time_used,
			l.out_time_used,
			l.arrival_time,
			l.exit_time,
			l.late_minutes,
			l.grade,
			l.deduction_days,
			l.overtime_minutes,
			l.overtime_offset_minutes,
			l.net_overtime_minutes,
			l.attendance_status,
			l.status as processing_status
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where}
		order by l.arrival_time asc, l.employee_name asc
		""",
		values,
		as_dict=True,
	)

	# Fallback: if no logs for the day (job not run), show checkins
	if not rows:
		rows = _fallback_from_checkins(date, filters, s, exempt)

	data = []
	totals = {"late_minutes": 0, "overtime_minutes": 0, "overtime_offset_minutes": 0, "net_overtime_minutes": 0}
	for r in rows:
		status = r.get("attendance_status") or ("Late" if r.get("grade") else "On Time")
		if status == "Late" and not r.get("grade"):
			status = "Late"
		if not status:
			status = "On Time"
		row = {
			"employee": r.get("employee"),
			"employee_name": r.get("employee_name"),
			"department": r.get("department"),
			"in_time": format_hhmm(r.get("in_time_used")),
			"arrival": format_hhmm(r.get("arrival_time")),
			"out_time": format_hhmm(r.get("out_time_used")),
			"exit_time": format_hhmm(r.get("exit_time")),
			"late_minutes": int(r.get("late_minutes") or 0),
			"late_grade": "" if status == "Covered by Overtime" else (r.get("grade") or ""),
			"overtime_minutes": int(r.get("overtime_minutes") or 0),
			"overtime_offset_minutes": int(r.get("overtime_offset_minutes") or 0),
			"net_overtime_minutes": int(r.get("net_overtime_minutes") or 0),
			"status": status,
		}
		for k in totals:
			totals[k] += row[k]
		data.append(row)

	columns = [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
		{"label": _("In Time"), "fieldname": "in_time", "fieldtype": "Data", "width": 80},
		{"label": _("Arrival"), "fieldname": "arrival", "fieldtype": "Data", "width": 80},
		{"label": _("Out Time"), "fieldname": "out_time", "fieldtype": "Data", "width": 80},
		{"label": _("Exit"), "fieldname": "exit_time", "fieldtype": "Data", "width": 80},
		{"label": _("Late (min)"), "fieldname": "late_minutes", "fieldtype": "Int", "width": 90},
		{"label": _("Grade"), "fieldname": "late_grade", "fieldtype": "Data", "width": 90},
		{"label": _("OT (min)"), "fieldname": "overtime_minutes", "fieldtype": "Int", "width": 85},
		{"label": _("OT Offset"), "fieldname": "overtime_offset_minutes", "fieldtype": "Int", "width": 85},
		{"label": _("Net OT"), "fieldname": "net_overtime_minutes", "fieldtype": "Int", "width": 85},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 140},
	]

	report_summary = [
		{"value": len(data), "label": _("Employees"), "datatype": "Int"},
		{"value": sum(1 for d in data if d["status"] == "Late"), "label": _("Late"), "datatype": "Int", "indicator": "orange"},
		{"value": sum(1 for d in data if d["status"] == "Covered by Overtime"), "label": _("Waived by OT"), "datatype": "Int", "indicator": "blue"},
		{"value": totals["net_overtime_minutes"], "label": _("Net OT (min)"), "datatype": "Int", "indicator": "green"},
	]

	chart = {
		"data": {
			"labels": [_("On Time"), _("Late"), _("Covered by Overtime"), _("Absent"), _("On Leave")],
			"datasets": [
				{
					"name": _("Count"),
					"values": [
						sum(1 for d in data if d["status"] == "On Time"),
						sum(1 for d in data if d["status"] == "Late"),
						sum(1 for d in data if d["status"] == "Covered by Overtime"),
						sum(1 for d in data if d["status"] == "Absent"),
						sum(1 for d in data if d["status"] == "On Leave"),
					],
				}
			],
		},
		"type": "donut",
		"colors": ["#22c55e", "#f97316", "#3b82f6", "#ef4444", "#a855f7"],
	}

	return columns, data, None, chart, report_summary


def _fallback_from_checkins(date, filters, s, exempt):
	checkins = frappe.get_all(
		"Employee Checkin",
		filters={"time": ["between", [datetime.combine(date, dtime.min), datetime.combine(date, dtime.max)]]},
		fields=["employee", "employee_name", "time"],
		order_by="time asc",
	)
	by_emp = {}
	for c in checkins:
		by_emp.setdefault(c.employee, []).append(c.time)
	out = []
	for emp, times in by_emp.items():
		if filters.get("employee") and emp != filters.employee:
			continue
		emp_det = frappe.db.get_value("Employee", emp, ["department", "company"], as_dict=True) or {}
		if filters.get("department") and emp_det.get("department") != filters.department:
			continue
		if filters.get("company") and emp_det.get("company") != filters.company:
			continue
		out.append({
			"employee": emp,
			"employee_name": frappe.db.get_value("Employee", emp, "employee_name") or emp,
			"department": emp_det.get("department"),
			"in_time_used": getattr(s, "arrival_cutoff", None),
			"out_time_used": getattr(s, "default_out_time", None),
			"arrival_time": times[0].time() if times else None,
			"exit_time": times[-1].time() if len(times) > 1 else None,
			"late_minutes": 0,
			"grade": "",
			"overtime_minutes": 0,
			"overtime_offset_minutes": 0,
			"net_overtime_minutes": 0,
			"attendance_status": "Exempt" if emp in exempt else "On Time",
		})
	return out
