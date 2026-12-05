import frappe
from frappe import _

from attendance_policy.tasks import format_hhmm, get_employee_timing, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	s = settings()

	conditions = ["e.status = 'Active'"]
	values = {}
	company = filters.get("company") or getattr(s, "company", None)
	if company:
		conditions.append("e.company = %(company)s")
		values["company"] = company
	if filters.get("department"):
		conditions.append("e.department = %(department)s")
		values["department"] = filters.department
	if filters.get("employee"):
		conditions.append("e.name = %(employee)s")
		values["employee"] = filters.employee

	where = " and ".join(conditions)
	employees = frappe.db.sql(
		f"""
		select e.name as employee, e.employee_name, e.department, e.designation, e.company
		from `tabEmployee` e
		where {where}
		order by e.department asc, e.employee_name asc
		""",
		values,
		as_dict=True,
	)

	data = []
	for emp in employees:
		t = get_employee_timing(emp.employee, s)
		row = {
			"employee": emp.employee,
			"employee_name": emp.employee_name,
			"department": emp.department,
			"designation": emp.designation,
			"company": emp.company,
			"in_time": format_hhmm(t["in_time"]),
			"out_time": format_hhmm(t["out_time"]),
			"overtime_allowed": "Yes" if t["overtime_allowed"] else "No",
			"overtime_until": format_hhmm(t["overtime_until"]) if t.get("overtime_until") else "",
			"source": t.get("source") or "Global Default",
		}
		# status filter: interpret as overtime allowed filter? keep simple
		if filters.get("status"):
			# allow filtering by "Overtime Allowed"/"No Overtime"
			if filters.status == "On Time":
				pass
		data.append(row)

	columns = [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 170},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 140},
		{"label": _("Designation"), "fieldname": "designation", "fieldtype": "Link", "options": "Designation", "width": 140},
		{"label": _("In Time"), "fieldname": "in_time", "fieldtype": "Data", "width": 90},
		{"label": _("Out Time"), "fieldname": "out_time", "fieldtype": "Data", "width": 90},
		{"label": _("Overtime Allowed"), "fieldname": "overtime_allowed", "fieldtype": "Data", "width": 120},
		{"label": _("Overtime Until"), "fieldname": "overtime_until", "fieldtype": "Data", "width": 110},
		{"label": _("Source"), "fieldname": "source", "fieldtype": "Data", "width": 120},
	]

	report_summary = [
		{"value": len(data), "label": _("Employees"), "datatype": "Int"},
		{"value": sum(1 for d in data if d["overtime_allowed"] == "Yes"), "label": _("Overtime Allowed"), "datatype": "Int", "indicator": "blue"},
	]
	return columns, data, None, None, report_summary
