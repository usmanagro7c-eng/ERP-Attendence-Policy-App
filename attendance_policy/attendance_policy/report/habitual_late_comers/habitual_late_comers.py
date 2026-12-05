import frappe
from frappe import _
from frappe.utils import get_first_day, today, cint

from attendance_policy.tasks import get_exempt_employees, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	min_count = cint(filters.min_count) or cint(
		frappe.db.get_single_value("Attendance Policy Settings", "habitual_threshold")
	) or 3
	s = settings()
	exempt_emps = list(get_exempt_employees(s))

	conditions = ["l.attendance_date between %(from_date)s and %(to_date)s"]
	values = {
		"from_date": filters.from_date or get_first_day(today()),
		"to_date": filters.to_date or today(),
		"min_count": min_count,
	}

	if filters.get("company"):
		conditions.append("e.company = %(company)s")
		values["company"] = filters.company
	if filters.get("department"):
		conditions.append("l.department = %(department)s")
		values["department"] = filters.department
	if filters.get("employee"):
		conditions.append("l.employee = %(employee)s")
		values["employee"] = filters.employee
	if filters.get("status"):
		conditions.append("l.attendance_status = %(status)s")
		values["status"] = filters.status
	if exempt_emps:
		conditions.append("l.employee not in %(exempt_emps)s")
		values["exempt_emps"] = tuple(exempt_emps)

	where = " and ".join(conditions)
	data = frappe.db.sql(
		f"""
		select
			l.employee,
			l.employee_name,
			l.department,
			sum(case when l.attendance_status='Late' and l.grade='Grade 1' then 1 else 0 end) as g1,
			sum(case when l.attendance_status='Late' and l.grade='Grade 2' then 1 else 0 end) as g2,
			sum(case when l.attendance_status='Late' and l.grade='Grade 3' then 1 else 0 end) as g3,
			sum(case when l.attendance_status='Late' then 1 else 0 end) as total,
			sum(case when l.attendance_status='Late' then coalesce(l.deduction_days,0) else 0 end) as days,
			sum(case when l.attendance_status='Covered by Overtime' then 1 else 0 end) as waived_days,
			sum(case when l.attendance_status='Late' then coalesce(l.late_minutes,0) else 0 end) as late_minutes,
			sum(coalesce(l.net_overtime_minutes,0)) as net_overtime_minutes
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where}
		group by l.employee, l.employee_name, l.department
		having sum(case when l.attendance_status='Late' then 1 else 0 end) >= %(min_count)s
		order by total desc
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
		{"label": _("Waived by OT"), "fieldname": "waived_days", "fieldtype": "Int", "width": 100},
		{"label": _("Late Minutes"), "fieldname": "late_minutes", "fieldtype": "Int", "width": 100},
		{"label": _("Deduction Days"), "fieldname": "days", "fieldtype": "Float", "precision": 2, "width": 110},
		{"label": _("Net OT (min)"), "fieldname": "net_overtime_minutes", "fieldtype": "Int", "width": 100},
	]

	chart = {
		"data": {
			"labels": [d.employee_name for d in data],
			"datasets": [{"name": _("Late count"), "values": [d.total for d in data]}],
		},
		"type": "bar",
		"colors": ["#f97316"],
	}
	report_summary = [
		{"value": len(data), "label": _("Habitual Late-Comers"), "datatype": "Int", "indicator": "red"},
		{"value": sum(int(d.total or 0) for d in data), "label": _("Total Late Days"), "datatype": "Int", "indicator": "orange"},
	]
	return columns, data, None, chart, report_summary
