import frappe
from frappe import _
from frappe.utils import flt, get_first_day, today


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date = filters.get("from_date") or get_first_day(today())
	to_date = filters.get("to_date") or today()

	conditions = ["l.attendance_date between %(from_date)s and %(to_date)s"]
	values = {"from_date": from_date, "to_date": to_date}
	if filters.get("company"):
		conditions.append("e.company = %(company)s")
		values["company"] = filters.company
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
			l.attendance_date,
			l.employee,
			l.employee_name,
			e.department,
			l.in_time_used,
			l.arrival_time,
			l.out_time_used,
			l.exit_time,
			coalesce(l.late_minutes,0) as late_minutes,
			coalesce(l.overtime_minutes,0) as overtime_minutes,
			coalesce(l.overtime_offset_minutes,0) as overtime_offset_minutes,
			coalesce(l.net_overtime_minutes,0) as net_overtime_minutes,
			l.attendance_status
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where}
		order by l.attendance_date asc, e.department asc, l.employee_name asc
		""",
		values,
		as_dict=True,
	)

	data = []
	for r in rows:
		net_hours = flt(r.net_overtime_minutes) / 60.0
		data.append({
			"attendance_date": r.attendance_date,
			"employee": r.employee,
			"employee_name": r.employee_name,
			"department": r.department,
			"in_time": _fmt_time(r.in_time_used),
			"arrival": _fmt_time(r.arrival_time),
			"out_time": _fmt_time(r.out_time_used),
			"exit_time": _fmt_time(r.exit_time),
			"late_minutes": int(r.late_minutes or 0),
			"overtime_minutes": int(r.overtime_minutes or 0),
			"overtime_offset_minutes": int(r.overtime_offset_minutes or 0),
			"net_overtime_minutes": int(r.net_overtime_minutes or 0),
			"net_overtime_hours": flt(net_hours, 2),
			"status": r.attendance_status or "",
		})

	# Totals per employee and per department
	totals = _build_totals(data)

	columns = [
		{"label": _("Date"), "fieldname": "attendance_date", "fieldtype": "Date", "width": 100},
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
		{"label": _("In Time"), "fieldname": "in_time", "fieldtype": "Data", "width": 75},
		{"label": _("Arrival"), "fieldname": "arrival", "fieldtype": "Data", "width": 75},
		{"label": _("Out Time"), "fieldname": "out_time", "fieldtype": "Data", "width": 75},
		{"label": _("Exit"), "fieldname": "exit_time", "fieldtype": "Data", "width": 75},
		{"label": _("Late (min)"), "fieldname": "late_minutes", "fieldtype": "Int", "width": 90},
		{"label": _("OT (min)"), "fieldname": "overtime_minutes", "fieldtype": "Int", "width": 85},
		{"label": _("OT Offset"), "fieldname": "overtime_offset_minutes", "fieldtype": "Int", "width": 85},
		{"label": _("Net OT (min)"), "fieldname": "net_overtime_minutes", "fieldtype": "Int", "width": 95},
		{"label": _("Net OT (hrs)"), "fieldname": "net_overtime_hours", "fieldtype": "Float", "precision": 2, "width": 95},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 130},
	]

	chart = _build_chart(data)
	report_summary = [
		{"value": sum(d["overtime_minutes"] for d in data), "label": _("Total OT (min)"), "datatype": "Int", "indicator": "blue"},
		{"value": sum(d["overtime_offset_minutes"] for d in data), "label": _("Used to Offset Late"), "datatype": "Int", "indicator": "orange"},
		{"value": sum(d["net_overtime_minutes"] for d in data), "label": _("Net OT (min)"), "datatype": "Int", "indicator": "green"},
	]
	return columns, data + totals, None, chart, report_summary


def _fmt_time(v):
	if not v:
		return ""
	if hasattr(v, "total_seconds"):
		total = int(v.total_seconds())
		return f"{(total // 3600) % 24:02d}:{(total % 3600) // 60:02d}"
	s = str(v)
	parts = s.split(":")
	if len(parts) >= 2:
		return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
	return s


def _build_totals(data):
	if not data:
		return []
	totals = []
	# per employee
	emp_map = {}
	for d in data:
		key = d["employee"]
		emp_map.setdefault(key, {"employee": key, "employee_name": d["employee_name"], "department": d["department"], "overtime_minutes":0, "overtime_offset_minutes":0, "net_overtime_minutes":0, "late_minutes":0})
		for k in ("overtime_minutes","overtime_offset_minutes","net_overtime_minutes","late_minutes"):
			emp_map[key][k] += d[k]
	for v in emp_map.values():
		totals.append({
			"attendance_date": None,
			"employee": v["employee"],
			"employee_name": f"TOTAL - {v['employee_name']}",
			"department": v["department"],
			"late_minutes": v["late_minutes"],
			"overtime_minutes": v["overtime_minutes"],
			"overtime_offset_minutes": v["overtime_offset_minutes"],
			"net_overtime_minutes": v["net_overtime_minutes"],
			"net_overtime_hours": flt(v["net_overtime_minutes"]/60.0,2),
			"status": "Employee Total",
			"is_total": 1,
		})
	# per department
	dept_map = {}
	for d in data:
		dept = d.get("department") or "(No Department)"
		dept_map.setdefault(dept, {"overtime_minutes":0,"overtime_offset_minutes":0,"net_overtime_minutes":0,"late_minutes":0})
		for k in ("overtime_minutes","overtime_offset_minutes","net_overtime_minutes","late_minutes"):
			dept_map[dept][k] += d[k]
	for dept, v in dept_map.items():
		totals.append({
			"attendance_date": None,
			"employee": None,
			"employee_name": f"DEPARTMENT TOTAL - {dept}",
			"department": dept if dept != "(No Department)" else None,
			"late_minutes": v["late_minutes"],
			"overtime_minutes": v["overtime_minutes"],
			"overtime_offset_minutes": v["overtime_offset_minutes"],
			"net_overtime_minutes": v["net_overtime_minutes"],
			"net_overtime_hours": flt(v["net_overtime_minutes"]/60.0,2),
			"status": "Department Total",
			"is_total": 1,
		})
	return totals


def _build_chart(data):
	# Top 15 employees by net OT hours
	emp = {}
	for d in data:
		name = d.get("employee_name") or d.get("employee")
		emp[name] = emp.get(name, 0) + flt(d.get("net_overtime_minutes") or 0)
	top = sorted(emp.items(), key=lambda x: x[1], reverse=True)[:15]
	return {
		"data": {
			"labels": [t[0] for t in top],
			"datasets": [{"name": _("Net OT (hours)"), "values": [round(t[1] / 60.0, 2) for t in top]}],
		},
		"type": "bar",
		"colors": ["#2563eb"],
	}
