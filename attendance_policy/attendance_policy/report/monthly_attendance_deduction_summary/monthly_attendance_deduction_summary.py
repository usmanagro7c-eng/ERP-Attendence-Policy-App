import frappe
from frappe import _
from frappe.utils import flt, get_first_day, get_last_day, getdate, now_datetime, today

from attendance_policy.tasks import get_exempt_employees, minutes_to_hhmm, settings


def execute(filters=None):
	filters = frappe._dict(filters or {})
	result = collect(filters)
	columns = get_columns()
	chart = get_chart(result["rows"])
	data_rows = [r for r in result["rows"] if not r.get("is_total")]
	total_row = next((r for r in result["rows"] if r.get("is_total")), {})
	summary = [
		{"value": len(data_rows), "label": _("Employees"), "datatype": "Int"},
		{"value": sum(int(r.get("late_days_total") or 0) for r in data_rows), "label": _("Late Days"), "datatype": "Int", "indicator": "orange"},
		{"value": sum(int(r.get("waived_by_overtime_days") or 0) for r in data_rows), "label": _("Waived by OT"), "datatype": "Int", "indicator": "blue"},
		{"value": sum(1 for r in data_rows if r.get("hours_status") == "Short"), "label": _("Hours Short"), "datatype": "Int", "indicator": "red"},
		{"value": total_row.get("hours_completion_pct") or 0, "label": _("Hours %"), "datatype": "Percent", "indicator": "green"},
		{"value": round(sum(flt(r.get("net_overtime_hours") or 0) for r in data_rows), 2), "label": _("Net OT Hours"), "datatype": "Float", "indicator": "blue"},
	]
	return columns, result["rows"], None, chart, summary


def collect(filters):
	filters = frappe._dict(filters or {})
	period_type = (filters.get("period_type") or "Month").strip()
	if period_type == "Year":
		year = int(filters.get("year") or getdate(filters.get("month") or today()).year)
		from_date = getdate(f"{year}-01-01")
		to_date = getdate(f"{year}-12-31")
	else:
		month = getdate(filters.get("month") or filters.get("from_date") or today())
		from_date = get_first_day(month)
		to_date = get_last_day(month)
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
	if filters.get("status"):
		conditions.append("l.attendance_status = %(status)s")
		values["status"] = filters.status
	if exempt:
		conditions.append("l.employee not in %(exempt)s")
		values["exempt"] = tuple(exempt)

	where = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""
		select
			l.employee,
			l.employee_name,
			e.department,
			count(*) as working_days,
			sum(case when l.attendance_status in ('On Time','Late','Covered by Overtime') then 1 else 0 end) as present_days,
			sum(case when l.attendance_status = 'Absent' then 1 else 0 end) as absent_days,
			sum(case when l.attendance_status = 'On Time' then 1 else 0 end) as on_time_days,
			sum(case when l.attendance_status = 'Late' and l.grade='Grade 1' then 1 else 0 end) as grade1_days,
			sum(case when l.attendance_status = 'Late' and l.grade='Grade 2' then 1 else 0 end) as grade2_days,
			sum(case when l.attendance_status = 'Late' and l.grade='Grade 3' then 1 else 0 end) as grade3_days,
			sum(case when l.attendance_status = 'Late' then 1 else 0 end) as late_days_total,
			sum(case when l.attendance_status = 'Covered by Overtime' then 1 else 0 end) as waived_by_overtime_days,
			sum(case when l.attendance_status = 'Late' then coalesce(l.late_minutes,0) else 0 end) as total_late_minutes,
			sum(coalesce(l.net_overtime_minutes,0)) as net_overtime_minutes,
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
				then 1 else 0 end) as missing_out_days
		from `tabLate Arrival Log` l
		left join `tabEmployee` e on e.name = l.employee
		where {where}
		group by l.employee, l.employee_name, e.department
		order by e.department asc, l.employee_name asc
		""",
		values,
		as_dict=True,
	)

	# Deduction totals from Late Deduction Entry for the month (by period_end in month)
	ded = frappe.db.sql(
		"""
		select employee,
			sum(coalesce(from_leave,0)) as leave_days_deducted,
			sum(coalesce(from_salary,0)) as salary_days_deducted,
			sum(coalesce(salary_amount,0)) as salary_amount_deducted
		from `tabLate Deduction Entry`
		where period_end between %(from_date)s and %(to_date)s
		group by employee
		""",
		values,
		as_dict=True,
	)
	ded_map = {d.employee: d for d in ded}

	out = []
	for r in rows:
		d = ded_map.get(r.employee, {})
		required_minutes = int(round(flt(r.get("required_minutes") or 0)))
		worked_minutes = int(round(flt(r.get("worked_minutes") or 0)))
		shortfall_minutes = required_minutes - worked_minutes
		completion = flt((worked_minutes / required_minutes) * 100, 2) if required_minutes > 0 else 0
		if required_minutes <= 0:
			hours_status = ""
		elif int(r.get("missing_out_days") or 0) > 0 and worked_minutes < required_minutes:
			hours_status = "Missing OUT"
		elif worked_minutes >= required_minutes:
			hours_status = "Complete"
		else:
			hours_status = "Short"
		out.append({
			"employee": r.employee,
			"employee_name": r.employee_name,
			"department": r.department,
			"working_days": int(r.working_days or 0),
			"present_days": int(r.present_days or 0),
			"absent_days": int(r.absent_days or 0),
			"on_time_days": int(r.on_time_days or 0),
			"grade1_days": int(r.grade1_days or 0),
			"grade2_days": int(r.grade2_days or 0),
			"grade3_days": int(r.grade3_days or 0),
			"late_days_total": int(r.late_days_total or 0),
			"waived_by_overtime_days": int(r.waived_by_overtime_days or 0),
			"total_late_minutes": int(r.total_late_minutes or 0),
			"leave_days_deducted": flt(d.get("leave_days_deducted") or 0, 4),
			"salary_days_deducted": flt(d.get("salary_days_deducted") or 0, 4),
			"salary_amount_deducted": flt(d.get("salary_amount_deducted") or 0, 2),
			"net_overtime_hours": flt((r.net_overtime_minutes or 0) / 60.0, 2),
			"net_overtime_minutes": int(r.net_overtime_minutes or 0),
			"required_hours": minutes_to_hhmm(required_minutes),
			"worked_hours": minutes_to_hhmm(worked_minutes),
			"shortfall_hours": minutes_to_hhmm(shortfall_minutes),
			"hours_completion_pct": completion,
			"hours_status": hours_status,
			"missing_out_days": int(r.get("missing_out_days") or 0),
		})

	# totals row
	if out:
		total_required = sum(int(round(flt(r.get("required_minutes") or 0))) for r in rows)
		total_worked = sum(int(round(flt(r.get("worked_minutes") or 0))) for r in rows)
		total_shortfall = total_required - total_worked
		total_completion = flt((total_worked / total_required) * 100, 2) if total_required > 0 else 0
		out.append({
			"employee": "",
			"employee_name": "TOTAL",
			"department": "",
			"working_days": sum(r["working_days"] for r in out),
			"present_days": sum(r["present_days"] for r in out),
			"absent_days": sum(r["absent_days"] for r in out),
			"on_time_days": sum(r["on_time_days"] for r in out),
			"grade1_days": sum(r["grade1_days"] for r in out),
			"grade2_days": sum(r["grade2_days"] for r in out),
			"grade3_days": sum(r["grade3_days"] for r in out),
			"late_days_total": sum(r["late_days_total"] for r in out),
			"waived_by_overtime_days": sum(r["waived_by_overtime_days"] for r in out),
			"total_late_minutes": sum(r["total_late_minutes"] for r in out),
			"leave_days_deducted": flt(sum(r["leave_days_deducted"] for r in out), 4),
			"salary_days_deducted": flt(sum(r["salary_days_deducted"] for r in out), 4),
			"salary_amount_deducted": flt(sum(r["salary_amount_deducted"] for r in out), 2),
			"net_overtime_hours": flt(sum(r["net_overtime_hours"] for r in out), 2),
			"net_overtime_minutes": sum(r["net_overtime_minutes"] for r in out),
			"required_hours": minutes_to_hhmm(total_required),
			"worked_hours": minutes_to_hhmm(total_worked),
			"shortfall_hours": minutes_to_hhmm(total_shortfall),
			"hours_completion_pct": total_completion,
			"hours_status": "Complete" if total_required > 0 and total_worked >= total_required else ("Short" if total_required > 0 else ""),
			"missing_out_days": sum(int(r.get("missing_out_days") or 0) for r in out),
			"is_total": 1,
		})

	return {"rows": out, "from_date": from_date, "to_date": to_date, "company": company, "department": filters.get("department")}


def get_columns():
	return [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
		{"label": _("Working Days"), "fieldname": "working_days", "fieldtype": "Int", "width": 95},
		{"label": _("Present"), "fieldname": "present_days", "fieldtype": "Int", "width": 75},
		{"label": _("Absent"), "fieldname": "absent_days", "fieldtype": "Int", "width": 75},
		{"label": _("On Time"), "fieldname": "on_time_days", "fieldtype": "Int", "width": 75},
		{"label": _("Late G1"), "fieldname": "grade1_days", "fieldtype": "Int", "width": 75},
		{"label": _("Late G2"), "fieldname": "grade2_days", "fieldtype": "Int", "width": 75},
		{"label": _("Late G3"), "fieldname": "grade3_days", "fieldtype": "Int", "width": 75},
		{"label": _("Late Days"), "fieldname": "late_days_total", "fieldtype": "Int", "width": 85},
		{"label": _("Waived by OT"), "fieldname": "waived_by_overtime_days", "fieldtype": "Int", "width": 100},
		{"label": _("Late Minutes"), "fieldname": "total_late_minutes", "fieldtype": "Int", "width": 100},
		{"label": _("Required Hrs"), "fieldname": "required_hours", "fieldtype": "Data", "width": 100},
		{"label": _("Worked Hrs"), "fieldname": "worked_hours", "fieldtype": "Data", "width": 100},
		{"label": _("Short/Extra Hrs"), "fieldname": "shortfall_hours", "fieldtype": "Data", "width": 110},
		{"label": _("Hours %"), "fieldname": "hours_completion_pct", "fieldtype": "Percent", "width": 85},
		{"label": _("Hours Status"), "fieldname": "hours_status", "fieldtype": "Data", "width": 100},
		{"label": _("Missing OUT Days"), "fieldname": "missing_out_days", "fieldtype": "Int", "width": 110},
		{"label": _("Leave Deducted"), "fieldname": "leave_days_deducted", "fieldtype": "Float", "precision": 2, "width": 110},
		{"label": _("Salary Deducted (Days)"), "fieldname": "salary_days_deducted", "fieldtype": "Float", "precision": 2, "width": 140},
		{"label": _("Salary Amount"), "fieldname": "salary_amount_deducted", "fieldtype": "Currency", "width": 120},
		{"label": _("Net OT Hours"), "fieldname": "net_overtime_hours", "fieldtype": "Float", "precision": 2, "width": 100},
	]


def get_chart(rows):
	rows = [r for r in rows if not r.get("is_total")]
	# by department
	dept = {}
	for r in rows:
		d = r.get("department") or "(No Department)"
		dept.setdefault(d, {"late": 0, "waived": 0})
		dept[d]["late"] += int(r.get("late_days_total") or 0)
		dept[d]["waived"] += int(r.get("waived_by_overtime_days") or 0)
	labels = list(dept.keys())
	return {
		"data": {
			"labels": labels,
			"datasets": [
				{"name": _("Late Days"), "values": [dept[k]["late"] for k in labels]},
				{"name": _("Waived by OT"), "values": [dept[k]["waived"] for k in labels]},
			],
		},
		"type": "bar",
		"colors": ["#f97316", "#3b82f6"],
	}


@frappe.whitelist()
def download_excel(month=None, company=None, department=None, period_type=None, year=None):
	frappe.only_for(["HR Manager", "HR User", "System Manager"])
	result = collect(frappe._dict(month=month, company=company, department=department, period_type=period_type, year=year))
	from io import BytesIO
	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Font, PatternFill
	from openpyxl.utils import get_column_letter

	wb = Workbook()
	ws = wb.active
	ws.title = "Monthly Summary"
	headers = [c["label"] for c in get_columns()]
	ws.append(headers)
	for cell in ws[1]:
		cell.fill = PatternFill("solid", fgColor="1F4E78")
		cell.font = Font(bold=True, color="FFFFFF")
		cell.alignment = Alignment(horizontal="center")

	for r in result["rows"]:
		ws.append([r.get(c["fieldname"]) for c in get_columns()])
		if r.get("is_total"):
			for cell in ws[ws.max_row]:
				cell.font = Font(bold=True)

	for col_idx, header in enumerate(headers, start=1):
		max_len = len(str(header))
		for col in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
			for cell in col:
				if cell.value is not None:
					max_len = max(max_len, len(str(cell.value)))
		ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 40)
	ws.freeze_panes = "A2"

	# meta sheet
	meta = wb.create_sheet("Meta")
	meta.append(["Field", "Value"])
	meta_rows = [
		["Report", "Monthly Attendance Deduction Summary"],
		["Period", f"{result['from_date']} to {result['to_date']}"],
		["Company", result.get("company") or "All"],
		["Department", result.get("department") or "All"],
		["Generated On", str(now_datetime())],
		["Generated By", frappe.session.user],
	]
	for row in meta_rows:
		meta.append(row)

	buf = BytesIO()
	wb.save(buf)
	from frappe.utils.file_manager import save_file
	fname = f"Monthly_Attendance_Deduction_Summary_{getdate(result['from_date']).strftime('%Y_%m')}.xlsx"
	file_doc = save_file(fname, buf.getvalue(), "Report", "Monthly Attendance Deduction Summary", is_private=1)
	return file_doc.file_url


@frappe.whitelist()
def download_pdf(month=None, company=None, department=None, period_type=None, year=None):
	frappe.only_for(["HR Manager", "HR User", "System Manager"])
	result = collect(frappe._dict(month=month, company=company, department=department, period_type=period_type, year=year))
	columns = get_columns()
	rows = result["rows"]
	company_name = frappe.db.get_value("Company", result.get("company"), "company_name") if result.get("company") else (result.get("company") or "All Companies")
	html = frappe.render_template(
		"attendance_policy/attendance_policy/report/monthly_attendance_deduction_summary/monthly_attendance_deduction_summary.html",
		{
			"columns": columns,
			"rows": rows,
			"from_date": result["from_date"],
			"to_date": result["to_date"],
			"company": company_name,
			"department": result.get("department") or "All",
			"generated_on": now_datetime(),
			"generated_by": frappe.session.user,
		},
	)
	from frappe.utils.pdf import get_pdf
	from frappe.utils.file_manager import save_file
	pdf_content = get_pdf(html)
	fname = f"Monthly_Attendance_Deduction_Summary_{getdate(result['from_date']).strftime('%Y_%m')}.pdf"
	file_doc = save_file(fname, pdf_content, "Report", "Monthly Attendance Deduction Summary", is_private=1)
	return file_doc.file_url

