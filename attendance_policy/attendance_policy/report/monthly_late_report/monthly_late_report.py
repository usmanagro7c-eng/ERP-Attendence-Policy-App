import frappe
from frappe import _
from frappe.utils import cint, flt, get_first_day, get_last_day, getdate, now, today

from attendance_policy.tasks import (
	calculate_employee_deduction,
	get_exempt_employees,
	settings,
)


def _resolve_period(filters):
	month = getdate(filters.get("month") or today())
	return get_first_day(month), get_last_day(month)


def _employee_info(names):
	names = [n for n in names if n]
	if not names:
		return {}
	rows = frappe.get_all(
		"Employee",
		filters={"name": ["in", names]},
		fields=[
			"name",
			"employee_name",
			"department",
			"designation",
			"company",
			"status",
			"date_of_joining",
			"relieving_date",
		],
	)
	return {r.get("name"): r for r in rows}


def _as_time_str(value):
	if not value:
		return ""
	if hasattr(value, "total_seconds"):
		total = int(value.total_seconds())
		return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"
	return str(value)


def collect(filters):
	"""Builds the monthly report dataset (summary, detail and deduction rows)."""
	filters = frappe._dict(filters or {})
	s = settings()
	start, end = _resolve_period(filters)
	threshold = cint(s.habitual_threshold) or 3
	exempt = list(get_exempt_employees(s))
	company = filters.get("company") or s.company
	department = filters.get("department")
	only_habitual = cint(filters.get("only_habitual"))

	log_filters = {"attendance_date": ["between", [start, end]]}
	if exempt:
		log_filters["employee"] = ["not in", exempt]

	logs_all = frappe.get_all(
		"Late Arrival Log",
		filters=log_filters,
		fields=[
			"name",
			"employee",
			"employee_name",
			"department",
			"attendance_date",
			"arrival_time",
			"exit_time",
			"grade",
			"deduction_days",
			"status",
			"deduction_entry",
		],
		order_by="attendance_date asc, employee asc",
	)

	ded_entries_all = frappe.get_all(
		"Late Deduction Entry",
		filters={"period_end": ["between", [start, end]]},
		fields=[
			"name",
			"employee",
			"employee_name",
			"period_end",
			"late_days",
			"from_leave",
			"from_salary",
			"salary_amount",
			"additional_salary",
			"journal_entry",
			"included_periods",
		],
		order_by="period_end asc, employee asc",
	)

	names = {l.get("employee") for l in logs_all} | {d.get("employee") for d in ded_entries_all}
	emp_map = _employee_info(names)

	def emp_ok(emp):
		info = emp_map.get(emp)
		if info:
			if company and info.get("company") and info.get("company") != company:
				return False
			if department and info.get("department") != department:
				return False
			return True
		# Employee record missing: only usable when no company/department filter
		return not company and not department

	logs = [l for l in logs_all if emp_ok(l.get("employee"))]
	deductions = [d for d in ded_entries_all if emp_ok(d.get("employee"))]

	ded_by_emp = {}
	for d in deductions:
		ded_by_emp[d.get("employee")] = d

	by_emp = {}
	for l in logs:
		by_emp.setdefault(l.get("employee"), []).append(l)

	employee_rows = {}

	# Include all active employees (even with zero lates) unless filtering habitual only
	if not only_habitual:
		emp_filters = {"status": "Active"}
		if company:
			emp_filters["company"] = company
		if department:
			emp_filters["department"] = department
		active = frappe.get_all(
			"Employee",
			filters=emp_filters,
			fields=[
				"name",
				"employee_name",
				"department",
				"designation",
				"company",
				"date_of_joining",
				"relieving_date",
			],
		)
		for e in active:
			if e.get("name") in exempt:
				continue
			if e.get("date_of_joining") and getdate(e.get("date_of_joining")) > end:
				continue
			if e.get("relieving_date") and getdate(e.get("relieving_date")) < start:
				continue
			employee_rows[e.get("name")] = {"info": e, "logs": []}

	for emp, ls in by_emp.items():
		info = emp_map.get(emp)
		if not info:
			first = ls[0]
			info = frappe._dict(
				name=emp,
				employee_name=first.get("employee_name"),
				department=first.get("department"),
				designation=None,
				company=None,
			)
		employee_rows.setdefault(emp, {"info": info, "logs": []})
		employee_rows[emp]["logs"] = ls

	rows = []
	for emp, payload in employee_rows.items():
		info = payload["info"]
		ls = payload["logs"]
		g1 = sum(1 for l in ls if l.get("grade") == "Grade 1")
		g2 = sum(1 for l in ls if l.get("grade") == "Grade 2")
		g3 = sum(1 for l in ls if l.get("grade") == "Grade 3")
		total = len(ls)
		days = flt(sum(flt(l.get("deduction_days")) for l in ls), 4)

		if only_habitual and total < threshold:
			continue

		entry = ded_by_emp.get(emp)
		if entry:
			leave_days = flt(entry.get("from_leave"))
			salary_days = flt(entry.get("from_salary"))
			salary_amount = flt(entry.get("salary_amount"))
			deduction_status = "Processed"
			if flt(entry.get("late_days")):
				days = flt(entry.get("late_days"))
		elif ls:
			calc = calculate_employee_deduction(emp, ls, end, s)
			leave_days = calc["from_leave"]
			salary_days = calc["from_salary"]
			salary_amount = calc["amount"]
			deduction_status = "Projected"
		else:
			leave_days = salary_days = salary_amount = 0
			deduction_status = ""

		dates = ", ".join(
			sorted({getdate(l.get("attendance_date")).strftime("%d %b") for l in ls})
		)

		rows.append(
			{
				"employee": emp,
				"employee_name": info.get("employee_name")
				or (ls[0].get("employee_name") if ls else emp),
				"department": info.get("department") or "",
				"designation": info.get("designation") or "",
				"g1": g1,
				"g2": g2,
				"g3": g3,
				"total": total,
				"habitual": "Yes" if total >= threshold else "No",
				"days": days,
				"leave_days": leave_days,
				"salary_days": salary_days,
				"salary_amount": salary_amount,
				"deduction_status": deduction_status,
				"dates": dates,
			}
		)

	rows.sort(key=lambda r: (-r["total"], (r["employee_name"] or "").lower()))

	included = {r["employee"] for r in rows}
	detail = [l for l in logs if l.get("employee") in included]
	if only_habitual:
		deductions = [d for d in deductions if d.get("employee") in included]

	return {
		"start": start,
		"end": end,
		"threshold": threshold,
		"company": company,
		"department": department,
		"only_habitual": only_habitual,
		"rows": rows,
		"detail": detail,
		"deductions": deductions,
	}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	result = collect(filters)

	columns = [
		{"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
		{"label": _("Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
		{"label": _("Designation"), "fieldname": "designation", "fieldtype": "Link", "options": "Designation", "width": 130},
		{"label": _("Grade 1"), "fieldname": "g1", "fieldtype": "Int", "width": 75},
		{"label": _("Grade 2"), "fieldname": "g2", "fieldtype": "Int", "width": 75},
		{"label": _("Grade 3"), "fieldname": "g3", "fieldtype": "Int", "width": 75},
		{"label": _("Total Late"), "fieldname": "total", "fieldtype": "Int", "width": 90},
		{"label": _("Habitual"), "fieldname": "habitual", "fieldtype": "Data", "width": 100},
		{"label": _("Deduction Days"), "fieldname": "days", "fieldtype": "Float", "precision": 2, "width": 115},
		{"label": _("Leave Days"), "fieldname": "leave_days", "fieldtype": "Float", "precision": 2, "width": 95},
		{"label": _("Salary Days"), "fieldname": "salary_days", "fieldtype": "Float", "precision": 2, "width": 95},
		{"label": _("Salary Amount"), "fieldname": "salary_amount", "fieldtype": "Currency", "width": 120},
		{"label": _("Deduction Status"), "fieldname": "deduction_status", "fieldtype": "Data", "width": 120},
		{"label": _("Late Dates"), "fieldname": "dates", "fieldtype": "Small Text", "width": 220},
	]

	return columns, result["rows"]


def _add_sheet(wb, title, headers, rows, number_formats=None):
	from openpyxl.styles import Alignment, Font, PatternFill
	from openpyxl.utils import get_column_letter

	ws = wb.create_sheet(title=title)
	ws.append(headers)

	header_fill = PatternFill("solid", fgColor="1F4E78")
	header_font = Font(bold=True, color="FFFFFF")
	for col_idx in range(1, len(headers) + 1):
		cell = ws.cell(row=1, column=col_idx)
		cell.fill = header_fill
		cell.font = header_font
		cell.alignment = Alignment(horizontal="center", vertical="center")

	for row in rows:
		ws.append(row)

	ws.freeze_panes = "A2"

	for col_idx, header in enumerate(headers, start=1):
		max_len = len(str(header))
		for col in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
			for cell in col:
				if cell.value is not None:
					max_len = max(max_len, len(str(cell.value)))
		ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 45)

	if number_formats:
		for header, fmt in number_formats.items():
			if header not in headers:
				continue
			col_idx = headers.index(header) + 1
			for col in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
				for cell in col:
					if cell.value is not None and not isinstance(cell.value, str):
						cell.number_format = fmt

	return ws


def _build_workbook(result):
	from openpyxl import Workbook

	wb = Workbook()
	wb.remove(wb.active)

	summary_headers = [
		"Employee",
		"Name",
		"Department",
		"Designation",
		"Grade 1",
		"Grade 2",
		"Grade 3",
		"Total Late",
		"Habitual",
		"Deduction Days",
		"Leave Days",
		"Salary Days",
		"Salary Amount",
		"Deduction Status",
		"Late Dates",
	]
	summary_rows = [
		[
			r["employee"],
			r["employee_name"],
			r["department"],
			r["designation"],
			r["g1"],
			r["g2"],
			r["g3"],
			r["total"],
			r["habitual"],
			r["days"],
			r["leave_days"],
			r["salary_days"],
			r["salary_amount"],
			r["deduction_status"],
			r["dates"],
		]
		for r in result["rows"]
	]
	summary_rows.append(
		[
			"TOTAL",
			"",
			"",
			"",
			sum(r["g1"] for r in result["rows"]),
			sum(r["g2"] for r in result["rows"]),
			sum(r["g3"] for r in result["rows"]),
			sum(r["total"] for r in result["rows"]),
			"",
			flt(sum(r["days"] for r in result["rows"]), 4),
			flt(sum(r["leave_days"] for r in result["rows"]), 4),
			flt(sum(r["salary_days"] for r in result["rows"]), 4),
			flt(sum(r["salary_amount"] for r in result["rows"]), 2),
			"",
			"",
		]
	)
	ws = _add_sheet(
		wb,
		_("Summary"),
		summary_headers,
		summary_rows,
		{
			"Deduction Days": "0.####",
			"Leave Days": "0.####",
			"Salary Days": "0.####",
			"Salary Amount": "#,##0.00",
		},
	)
	from openpyxl.styles import Font

	for cell in ws[ws.max_row]:
		cell.font = Font(bold=True)

	detail_headers = [
		"Date",
		"Day",
		"Employee",
		"Name",
		"Department",
		"Arrival",
		"Exit",
		"Grade",
		"Deduction Days",
		"Status",
		"Deduction Entry",
	]
	detail_rows = []
	for l in result["detail"]:
		d = getdate(l.get("attendance_date"))
		detail_rows.append(
			[
				d.strftime("%Y-%m-%d"),
				d.strftime("%A"),
				l.get("employee"),
				l.get("employee_name"),
				l.get("department"),
				_as_time_str(l.get("arrival_time")),
				_as_time_str(l.get("exit_time")),
				l.get("grade"),
				flt(l.get("deduction_days")),
				l.get("status"),
				l.get("deduction_entry") or "",
			]
		)
	_add_sheet(
		wb,
		_("Date-wise Detail"),
		detail_headers,
		detail_rows,
		{"Deduction Days": "0.####"},
	)

	deduction_headers = [
		"Period End",
		"Employee",
		"Name",
		"Late Days",
		"From Leave",
		"From Salary",
		"Salary Amount",
		"Additional Salary",
		"Journal Entry",
		"Included Periods",
	]
	deduction_rows = [
		[
			str(x.get("period_end") or ""),
			x.get("employee"),
			x.get("employee_name"),
			flt(x.get("late_days")),
			flt(x.get("from_leave")),
			flt(x.get("from_salary")),
			flt(x.get("salary_amount")),
			x.get("additional_salary") or "",
			x.get("journal_entry") or "",
			x.get("included_periods") or "",
		]
		for x in result["deductions"]
	]
	_add_sheet(
		wb,
		_("Deductions"),
		deduction_headers,
		deduction_rows,
		{
			"Late Days": "0.####",
			"From Leave": "0.####",
			"From Salary": "0.####",
			"Salary Amount": "#,##0.00",
		},
	)

	meta_rows = [
		["Report", "Monthly Late Report"],
		["Period", f"{result['start']} to {result['end']}"],
		["Company", result["company"] or "All"],
		["Department", result["department"] or "All"],
		["Habitual Threshold", result["threshold"]],
		["Only Habitual", "Yes" if result["only_habitual"] else "No"],
		["Total Employees", len(result["rows"])],
		["Habitual Employees", sum(1 for r in result["rows"] if r["habitual"] == "Yes")],
		["Total Late Logs", len(result["detail"])],
		["Total Deduction Days", flt(sum(r["days"] for r in result["rows"]), 4)],
		["Generated On", now()],
		[
			"Note",
			"Leave/Salary split is actual where a processed Late Deduction Entry exists; "
			"otherwise projected from current leave balance. Deduction Days is the sum of "
			"Late Arrival Log deduction days for the selected month.",
		],
	]
	_add_sheet(wb, _("Meta"), ["Field", "Value"], meta_rows)

	return wb


@frappe.whitelist()
def download_excel(month=None, department=None, company=None, only_habitual=0):
	frappe.only_for(["HR Manager", "HR User", "System Manager"])
	filters = frappe._dict(
		month=month,
		department=department,
		company=company,
		only_habitual=only_habitual,
	)
	result = collect(filters)

	from io import BytesIO

	from frappe.utils.file_manager import save_file

	wb = _build_workbook(result)
	buffer = BytesIO()
	wb.save(buffer)

	fname = f"Monthly_Late_Report_{getdate(result['start']).strftime('%Y_%m')}.xlsx"
	file_doc = save_file(fname, buffer.getvalue(), "Report", "Monthly Late Report", is_private=1)
	return file_doc.file_url
