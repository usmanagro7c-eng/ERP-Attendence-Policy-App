import frappe
from frappe import _
from frappe.utils import flt, get_first_day, get_last_day, getdate, today

from attendance_policy.tasks import get_exempt_employees, minutes_to_hhmm, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	rows = get_rows(filters)
	columns = get_columns(filters)
	data_rows = [r for r in rows if not r.get("is_total")]
	total = next((r for r in rows if r.get("is_total")), {})
	summary = [
		{"value": len(data_rows), "label": _("Rows"), "datatype": "Int"},
		{"value": sum(1 for r in data_rows if r.get("hours_status") == "Complete"), "label": _("Complete"), "datatype": "Int", "indicator": "green"},
		{"value": sum(1 for r in data_rows if r.get("hours_status") == "Short"), "label": _("Short"), "datatype": "Int", "indicator": "red"},
		{"value": sum(1 for r in data_rows if r.get("hours_status") == "Missing OUT"), "label": _("Missing OUT"), "datatype": "Int", "indicator": "orange"},
		{"value": total.get("hours_completion_pct") or 0, "label": _("Completion %"), "datatype": "Percent"},
	]
	chart = get_chart(data_rows, filters)
	return columns, rows, None, chart, summary


def _get_range(filters):
	pt = (filters.get("period_type") or "Month").strip()
	if pt == "Day":
		d = getdate(filters.get("date") or today())
		return d, d, pt
	if pt == "Year":
		year = int(filters.get("year") or getdate(filters.get("month") or today()).year)
		return getdate(f"{year}-01-01"), getdate(f"{year}-12-31"), pt
	month = getdate(filters.get("month") or filters.get("from_date") or today())
	return get_first_day(month), get_last_day(month), "Month"


def get_rows(filters):
	from_date, to_date, period_type = _get_range(filters)
	s = settings()
	exempt = get_exempt_employees(s)
	conditions = ["l.attendance_date between %(from_date)s and %(to_date)s"]
	values = {"from_date": from_date, "to_date": to_date}
	company = filters.get("company") or getattr(s, "company", None)
	if company:
		conditions.append("e.company = %(company)s")
		values["company"] = company
	if filters.get("department"):
		conditions.append("e.department = %(department)s")
		values["department"] = filters.department
	if filters.get("employee"):
		conditions.append("l.employee = %(employee)s")
		values["employee"] = filters.employee
	if exempt:
		conditions.append("l.employee not in %(exempt)s")
		values["exempt"] = tuple(exempt)
	where = " and ".join(conditions)

	group = "l.employee, l.employee_name, e.department" if period_type != "Day" else "l.employee, l.employee_name, e.department, l.attendance_date"
	order = "e.department asc, l.employee_name asc" if period_type != "Day" else "l.attendance_date asc, e.department asc, l.employee_name asc"
	date_select = "l.attendance_date as attendance_date," if period_type == "Day" else "min(l.attendance_date) as from_date, max(l.attendance_date) as to_date,"

	rows = frappe.db.sql(
		f"""
		select
			l.employee,
			l.employee_name,
			e.department,
			{date_select}
			count(*) as days_count,
			sum(case when l.attendance_status in ('On Time','Late','Covered by Overtime','Absent')
				then 1 else 0 end) as counted_days,
			sum(case
				when l.attendance_status in ('On Time','Late','Covered by Overtime','Absent')
					and l.in_time_used is not null and l.out_time_used is not null
				then greatest(time_to_sec(timediff(l.out_time_used, l.in_time_used)) / 60, 0)
				else 0 end) as required_minutes,
			sum(case
				when l.attendance_status in ('On Time','Late','Covered by Overtime','Absent')
					and l.arrival_time is not null and l.exit_time is not null
				then greatest(time_to_sec(timediff(l.exit_time, l.arrival_time)) / 60, 0)
				else 0 end) as worked_minutes,
			sum(case
				when l.attendance_status in ('On Time','Late','Covered by Overtime')
					and l.arrival_time is not null and l.exit_time is null
				then 1 else 0 end) as missing_out_days,
			sum(case when l.attendance_status='Absent' then 1 else 0 end) as absent_days
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where}
		group by {group}
		order by {order}
		""",
		values,
		as_dict=True,
	)

	out = []
	for r in rows:
		required = int(round(flt(r.get("required_minutes") or 0)))
		worked = int(round(flt(r.get("worked_minutes") or 0)))
		shortfall = required - worked
		pct = flt((worked / required) * 100, 2) if required > 0 else 0
		if required <= 0:
			status = ""
		elif int(r.get("missing_out_days") or 0) > 0 and worked < required:
			status = "Missing OUT"
		elif worked >= required:
			status = "Complete"
		else:
			status = "Short"
		row = {
			"employee": r.employee,
			"employee_name": r.employee_name,
			"department": r.department,
			"required_hours": minutes_to_hhmm(required),
			"worked_hours": minutes_to_hhmm(worked),
			"shortfall_hours": minutes_to_hhmm(shortfall),
			"hours_completion_pct": pct,
			"hours_status": status,
			"missing_out_days": int(r.get("missing_out_days") or 0),
			"absent_days": int(r.get("absent_days") or 0),
			"days_count": int(r.get("counted_days") or 0),
			"required_minutes_raw": required,
			"worked_minutes_raw": worked,
		}
		if period_type == "Day":
			row["attendance_date"] = r.get("attendance_date")
		else:
			row["from_date"] = r.get("from_date")
			row["to_date"] = r.get("to_date")
		out.append(row)

	if out:
		total_required = sum(r["required_minutes_raw"] for r in out)
		total_worked = sum(r["worked_minutes_raw"] for r in out)
		total_shortfall = total_required - total_worked
		total_pct = flt((total_worked / total_required) * 100, 2) if total_required > 0 else 0
		total_row = {
			"employee": "",
			"employee_name": "TOTAL",
			"department": "",
			"required_hours": minutes_to_hhmm(total_required),
			"worked_hours": minutes_to_hhmm(total_worked),
			"shortfall_hours": minutes_to_hhmm(total_shortfall),
			"hours_completion_pct": total_pct,
			"hours_status": "Complete" if total_required > 0 and total_worked >= total_required else ("Short" if total_required > 0 else ""),
			"missing_out_days": sum(r["missing_out_days"] for r in out),
			"absent_days": sum(r["absent_days"] for r in out),
			"days_count": sum(r["days_count"] for r in out),
			"is_total": 1,
		}
		if period_type == "Day":
			total_row["attendance_date"] = ""
		else:
			total_row["from_date"] = from_date
			total_row["to_date"] = to_date
		out.append(total_row)

	return out


def get_columns(filters):
	period_type = (filters.get("period_type") or "Month").strip()
	cols = [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Employee Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 170},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
	]
	if period_type == "Day":
		cols.append({"label": _("Date"), "fieldname": "attendance_date", "fieldtype": "Date", "width": 110})
	else:
		cols.extend([
			{"label": _("From Date"), "fieldname": "from_date", "fieldtype": "Date", "width": 100},
			{"label": _("To Date"), "fieldname": "to_date", "fieldtype": "Date", "width": 100},
		])
	cols.extend([
		{"label": _("Days Counted"), "fieldname": "days_count", "fieldtype": "Int", "width": 95},
		{"label": _("Required Hours"), "fieldname": "required_hours", "fieldtype": "Data", "width": 110},
		{"label": _("Worked Hours"), "fieldname": "worked_hours", "fieldtype": "Data", "width": 110},
		{"label": _("Short/Extra Hours"), "fieldname": "shortfall_hours", "fieldtype": "Data", "width": 120},
		{"label": _("Completion %"), "fieldname": "hours_completion_pct", "fieldtype": "Percent", "width": 100},
		{"label": _("Hours Status"), "fieldname": "hours_status", "fieldtype": "Data", "width": 110},
		{"label": _("Missing OUT Days"), "fieldname": "missing_out_days", "fieldtype": "Int", "width": 120},
		{"label": _("Absent Days"), "fieldname": "absent_days", "fieldtype": "Int", "width": 95},
	])
	return cols


def get_chart(rows, filters):
	if not rows:
		return None
	labels = [r.get("employee_name") or r.get("employee") for r in rows[:20]]
	return {
		"data": {
			"labels": labels,
			"datasets": [
				{"name": _("Completion %"), "values": [flt(r.get("hours_completion_pct") or 0) for r in rows[:20]]},
			],
		},
		"type": "bar",
		"colors": ["#16a34a"],
	}