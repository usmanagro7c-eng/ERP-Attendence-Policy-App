import frappe
from frappe import _
from frappe.utils import get_first_day, today

from attendance_policy.tasks import get_exempt_employees, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date = filters.from_date or get_first_day(today())
	to_date = filters.to_date or today()

	conditions = ["l.attendance_date between %(from_date)s and %(to_date)s"]
	values = {"from_date": from_date, "to_date": to_date}

	if filters.get("employee"):
		conditions.append("l.employee = %(employee)s")
		values["employee"] = filters.employee
	if filters.get("department"):
		conditions.append("l.department = %(department)s")
		values["department"] = filters.department
	if filters.get("company"):
		conditions.append("e.company = %(company)s")
		values["company"] = filters.company
	if filters.get("status"):
		conditions.append("l.attendance_status = %(status)s")
		values["status"] = filters.status

	s = settings()
	exempt_emps = list(get_exempt_employees(s))
	if exempt_emps:
		conditions.append("l.employee not in %(exempt_emps)s")
		values["exempt_emps"] = tuple(exempt_emps)

	where_clause = " and ".join(conditions)

	data = frappe.db.sql(
		f"""
		select
			l.employee,
			l.employee_name,
			l.department,
			sum(case when l.attendance_status = 'Late' and l.grade = 'Grade 1' then 1 else 0 end) as g1,
			sum(case when l.attendance_status = 'Late' and l.grade = 'Grade 2' then 1 else 0 end) as g2,
			sum(case when l.attendance_status = 'Late' and l.grade = 'Grade 3' then 1 else 0 end) as g3,
			sum(case when l.attendance_status = 'Late' then 1 else 0 end) as total,
			sum(case when l.attendance_status = 'Covered by Overtime' then 1 else 0 end) as waived_days,
			sum(case when l.attendance_status = 'Late' then coalesce(l.late_minutes,0) else 0 end) as total_late_minutes,
			sum(coalesce(l.net_overtime_minutes,0)) as net_overtime_minutes,
			group_concat(distinct case when l.attendance_status = 'Late' then date_format(l.attendance_date, '%%d %%b') end order by l.attendance_date separator ', ') as dates
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where_clause}
		group by l.employee, l.employee_name, l.department
		having total > 0 or waived_days > 0
		order by total desc, l.employee_name asc
		""",
		values,
		as_dict=True,
	)

	columns = [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 140},
		{"label": _("Grade 1"), "fieldname": "g1", "fieldtype": "Int", "width": 80},
		{"label": _("Grade 2"), "fieldname": "g2", "fieldtype": "Int", "width": 80},
		{"label": _("Grade 3"), "fieldname": "g3", "fieldtype": "Int", "width": 80},
		{"label": _("Total Late"), "fieldname": "total", "fieldtype": "Int", "width": 90},
		{"label": _("Waived by Overtime (days)"), "fieldname": "waived_days", "fieldtype": "Int", "width": 170},
		{"label": _("Late Minutes"), "fieldname": "total_late_minutes", "fieldtype": "Int", "width": 110},
		{"label": _("Net OT (min)"), "fieldname": "net_overtime_minutes", "fieldtype": "Int", "width": 100},
		{"label": _("Dates Late"), "fieldname": "dates", "fieldtype": "Small Text", "width": 220},
	]

	chart = {
		"data": {
			"labels": [d.employee_name or d.employee for d in data],
			"datasets": [
				{"name": _("Grade 1"), "values": [d.g1 for d in data]},
				{"name": _("Grade 2"), "values": [d.g2 for d in data]},
				{"name": _("Grade 3"), "values": [d.g3 for d in data]},
			],
		},
		"type": "bar",
		"barOptions": {"stacked": 1},
		"colors": ["#f59e0b", "#f97316", "#ef4444"],
	}

	report_summary = [
		{"value": sum(int(d.total or 0) for d in data), "label": _("Total Late"), "datatype": "Int", "indicator": "orange"},
		{"value": sum(int(d.waived_days or 0) for d in data), "label": _("Waived by OT"), "datatype": "Int", "indicator": "blue"},
	]
	return columns, data, None, chart, report_summary
