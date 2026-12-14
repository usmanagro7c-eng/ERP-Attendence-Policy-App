import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	cint,
	flt,
	get_last_day,
	get_time,
	getdate,
	now_datetime,
	validate_email_address,
)


def _norm_time(value):
	if value is None or value == "":
		return ""
	t = get_time(value)
	return t.strftime("%H:%M:%S")


class AttendancePolicySettings(Document):
	def validate(self):
		self.validate_fractions()
		self.validate_timings()
		self.validate_numeric_fields()
		self.validate_leave_types()
		self.validate_salary_component()
		self.validate_journal_entry_settings()
		self.validate_recipients()
		self.validate_exempt_employees()
		self.validate_employee_timings()

	def validate_fractions(self):
		for fld in ["grade1_deduction", "grade2_deduction", "grade3_deduction"]:
			val = flt(self.get(fld))
			if val < 0 or val > 1:
				frappe.throw(_("{0} deduction fraction must be between 0.0 and 1.0.").format(fld.replace("_", " ").title()))

		full_day = flt(self.full_day_deduction)
		if full_day < 0 or full_day > 1:
			frappe.throw(_("Full-day deduction fraction must be between 0.0 and 1.0."))

	def validate_timings(self):
		# Office timings (display/defaults)
		office_in = get_time(self.office_in_time or self.arrival_cutoff or "09:00:00")
		office_out = get_time(self.office_out_time or self.default_out_time or "18:00:00")
		if office_out <= office_in:
			frappe.throw(_("Office OUT Time must be after Office IN Time."))

		# Late/deduction rule timings
		arrival = get_time(self.arrival_cutoff or self.office_in_time or "09:00:00")
		g1 = get_time(self.grade1_end or "10:00:00")
		g2 = get_time(self.grade2_end or "11:00:00")
		second_half = get_time(self.second_half_cutoff or "13:30:00")

		if not (arrival < g1 < g2 < second_half):
			frappe.throw(_("Late rule timings must be in order: Late Starts After < Grade 1 Late Until < Grade 2 Late Until < Full Day Late From."))

		# keep legacy/default_out_time in sync for backward compat
		if not self.office_in_time:
			self.office_in_time = self.arrival_cutoff
		if not self.office_out_time:
			self.office_out_time = self.default_out_time or "18:00:00"
		self.default_out_time = self.office_out_time or self.default_out_time or "18:00:00"
		# keep arrival_cutoff synced when only office_in_time is provided
		if not self.arrival_cutoff:
			self.arrival_cutoff = self.office_in_time

		# global overtime defaults
		if cint(getattr(self, "default_overtime_allowed", 0)):
			if not self.default_overtime_until:
				frappe.throw(_("Overtime Until (Default) is required when Overtime Allowed (Default) is enabled."))
			ot_until = get_time(self.default_overtime_until)
			out_t = get_time(self.default_out_time or self.office_out_time or "18:00:00")
			if ot_until <= out_t:
				frappe.throw(_("Overtime Until (Default) must be after Office OUT Time."))
		else:
			self.default_overtime_until = None

	def validate_numeric_fields(self):
		if cint(self.salary_days_divisor) <= 0:
			frappe.throw(_("Days in month for per-day salary divisor must be greater than 0."))
		if cint(self.habitual_threshold) < 1:
			frappe.throw(_("Habitual late-comer threshold must be at least 1."))
		if cint(self.max_consecutive_casual) < 1:
			frappe.throw(_("Max consecutive casual days must be at least 1."))
		if cint(self.max_encashable_days) < 0:
			frappe.throw(_("Max encashable casual days cannot be negative."))

	def validate_leave_types(self):
		if not self.casual_leave_type or not self.annual_leave_type:
			frappe.throw(_("Both Casual/Sick Leave Type and Annual Leave Type must be configured."))
		if self.casual_leave_type == self.annual_leave_type:
			frappe.throw(_("Casual Leave Type and Annual Leave Type must be different."))

	def validate_salary_component(self):
		if self.salary_component:
			ctype = frappe.db.get_value("Salary Component", self.salary_component, "type")
			if ctype != "Deduction":
				frappe.throw(_("Salary Component '{0}' must be of type 'Deduction'.").format(self.salary_component))

	def validate_journal_entry_settings(self):
		if self.create_journal_entry:
			if not self.je_debit_account or not self.je_credit_account:
				frappe.throw(_("Both Debit Account and Credit Account are mandatory when Create Journal Entry is enabled."))

			if self.company:
				for acc in [self.je_debit_account, self.je_credit_account]:
					acc_comp = frappe.db.get_value("Account", acc, "company")
					if acc_comp and acc_comp != self.company:
						frappe.throw(_("Account '{0}' does not belong to Company '{1}'.").format(acc, self.company))

			for acc in [self.je_debit_account, self.je_credit_account]:
				atype = frappe.db.get_value("Account", acc, "account_type")
				if atype in ("Receivable", "Payable"):
					frappe.throw(_("Account '{0}' cannot be of type Receivable or Payable. Please select general asset/expense accounts.").format(acc))

	def validate_recipients(self):
		if self.report_recipients:
			emails = [e.strip() for e in self.report_recipients.replace("\n", ",").split(",") if e.strip()]
			for email in emails:
				validate_email_address(email, throw=True)

	def validate_exempt_employees(self):
		seen = set()
		for row in getattr(self, "exempt_employees", []) or []:
			if row.employee:
				if row.employee in seen:
					frappe.throw(_("Employee {0} is added more than once in Exempt Employees table.").format(row.employee))
				seen.add(row.employee)

	def validate_employee_timings(self):
		seen = set()
		for row in getattr(self, "employee_timings", []) or []:
			emp = (row.employee or "").strip()
			if not emp:
				continue
			if emp in seen:
				frappe.throw(_("Employee {0} is added more than once in Employee Timings table.").format(emp))
			seen.add(emp)

			in_time = get_time(row.in_time) if row.in_time else None
			out_time = get_time(row.out_time) if row.out_time else None
			if not in_time or not out_time:
				frappe.throw(_("Row {0}: In Time and Out Time are required for employee {1}.").format(row.idx, emp))
			if out_time <= in_time:
				frappe.throw(_("Row {0}: Out Time must be after In Time for employee {1}.").format(row.idx, emp))

			if cint(row.overtime_allowed):
				if not row.overtime_until:
					frappe.throw(_("Row {0}: Overtime Until is required when overtime is allowed for employee {1}.").format(row.idx, emp))
				ot_until = get_time(row.overtime_until)
				if ot_until <= out_time:
					frappe.throw(_("Row {0}: Overtime Until must be after Out Time for employee {1}.").format(row.idx, emp))
			else:
				# normalize
				row.overtime_until = None

	def on_update(self):
		self.cleanup_exempt_employee_pending_logs()
		self.log_timing_changes()

	def cleanup_exempt_employee_pending_logs(self):
		exempt_emps = [r.employee.strip() for r in getattr(self, "exempt_employees", []) or [] if r.employee]
		if exempt_emps:
			frappe.db.delete("Late Arrival Log", {
				"employee": ["in", exempt_emps],
				"status": "Pending",
			})

	def _timing_snapshot(self, doc):
		snap = {}
		for row in getattr(doc, "employee_timings", []) or []:
			emp = (row.employee or "").strip()
			if not emp:
				continue
			snap[emp] = {
				"in_time": _norm_time(row.in_time),
				"out_time": _norm_time(row.out_time),
				"overtime_allowed": cint(row.overtime_allowed),
				"overtime_until": _norm_time(row.overtime_until) if cint(row.overtime_allowed) else "",
			}
		return snap

	def log_timing_changes(self):
		prev = self.get_doc_before_save()
		if not prev:
			# On first save, log created rows as new values
			prev_snap = {}
		else:
			prev_snap = self._timing_snapshot(prev)
		new_snap = self._timing_snapshot(self)

		changed_by = frappe.session.user
		changed_on = now_datetime()
		labels = {
			"in_time": "In Time",
			"out_time": "Out Time",
			"overtime_allowed": "Overtime Allowed",
			"overtime_until": "Overtime Until",
		}

		employees = sorted(set(prev_snap.keys()) | set(new_snap.keys()))
		for emp in employees:
			old = prev_snap.get(emp)
			new = new_snap.get(emp)
			if old == new:
				continue
			if not old and new:
				# new row - log all non-empty fields
				for key, label in labels.items():
					new_val = new.get(key)
					if new_val in ("", 0, None):
						continue
					self._insert_timing_change(emp, label, "", new_val, changed_by, changed_on, "Settings Save")
				continue
			if old and not new:
				for key, label in labels.items():
					old_val = old.get(key)
					if old_val in ("", 0, None):
						continue
					self._insert_timing_change(emp, label, old_val, "", changed_by, changed_on, "Settings Save")
				continue
			for key, label in labels.items():
				old_val = old.get(key)
				new_val = new.get(key)
				if old_val == new_val:
					continue
				self._insert_timing_change(emp, label, old_val, new_val, changed_by, changed_on, "Settings Save")

	def _insert_timing_change(self, employee, field_label, old_value, new_value, changed_by, changed_on, source):
		frappe.get_doc({
			"doctype": "Attendance Timing Change Log",
			"employee": employee,
			"field_label": field_label,
			"old_value": "" if old_value is None else str(old_value),
			"new_value": "" if new_value is None else str(new_value),
			"changed_by": changed_by,
			"changed_on": changed_on,
			"source": source,
		}).insert(ignore_permissions=True)


@frappe.whitelist()
def process_month_end(period_end, dry_run=False):
	"""Manually trigger month-end processing for a given date.
	period_end: YYYY-MM-DD (must be last day of month)
	dry_run: if True, returns preview without committing changes
	"""
	frappe.only_for(["HR Manager", "System Manager"])
	from attendance_policy.tasks import run_month_end_process

	period_end = getdate(period_end)
	if period_end != get_last_day(period_end):
		frappe.throw(_("Period end must be the last day of the month ({0})").format(get_last_day(period_end)))

	dry_run = cint(dry_run)
	result = run_month_end_process(period_end, dry_run=dry_run, triggered_by="Settings UI")
	if not dry_run:
		try:
			from attendance_policy.monthly_report import generate_monthly_attendance_report
			company = frappe.db.get_single_value("Attendance Policy Settings", "company") or frappe.db.get_single_value("Global Defaults", "default_company")
			res = generate_monthly_attendance_report(month=period_end, company=company, force=0, generated_by=frappe.session.user, lock=1)
			if isinstance(result, dict):
				result["monthly_report"] = res
		except Exception:
			frappe.log_error(title="Monthly attendance report generation failed (manual month-end)")
	return result


@frappe.whitelist()
def bulk_update_employee_timings(employees, in_time, out_time, overtime_allowed=0, overtime_until=None, department=None, designation=None):
	"""Bulk add/update employee timing rows in Attendance Policy Settings."""
	frappe.only_for(["HR Manager", "System Manager"])
	if isinstance(employees, str):
		import json
		employees = json.loads(employees)

	# If filters provided but no explicit employees, resolve
	if (not employees) and (department or designation):
		filters = {"status": "Active"}
		if department:
			filters["department"] = department
		if designation:
			filters["designation"] = designation
		employees = frappe.get_all("Employee", filters=filters, pluck="name")

	employees = [e for e in (employees or []) if e]
	if not employees:
		frappe.throw(_("No employees selected."))

	doc = frappe.get_single("Attendance Policy Settings")
	existing = { (row.employee or "").strip(): row for row in (doc.employee_timings or []) if row.employee }
	updated = 0
	added = 0
	for emp in employees:
		if emp in existing:
			row = existing[emp]
			row.in_time = in_time
			row.out_time = out_time
			row.overtime_allowed = cint(overtime_allowed)
			row.overtime_until = overtime_until if cint(overtime_allowed) else None
			updated += 1
		else:
			doc.append("employee_timings", {
				"employee": emp,
				"in_time": in_time,
				"out_time": out_time,
				"overtime_allowed": cint(overtime_allowed),
				"overtime_until": overtime_until if cint(overtime_allowed) else None,
			})
			added += 1

	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"updated": updated, "added": added, "total": len(employees)}


@frappe.whitelist()
def download_monthly_report_excel(month=None, company=None, department=None):
	"""Download Monthly Attendance & Deduction Summary as Excel."""
	frappe.only_for(["HR Manager", "HR User", "System Manager"])
	from attendance_policy.attendance_policy.report.monthly_attendance_deduction_summary.monthly_attendance_deduction_summary import download_excel
	return download_excel(month=month, company=company, department=department)


@frappe.whitelist()
def download_monthly_report_pdf(month=None, company=None, department=None):
	"""Download Monthly Attendance & Deduction Summary as PDF."""
	frappe.only_for(["HR Manager", "HR User", "System Manager"])
	from attendance_policy.attendance_policy.report.monthly_attendance_deduction_summary.monthly_attendance_deduction_summary import download_pdf
	return download_pdf(month=month, company=company, department=department)


@frappe.whitelist()
def download_month_end_dry_run_excel(period_end):
	"""Export month-end dry run preview as Excel."""
	frappe.only_for(["HR Manager", "System Manager"])
	from io import BytesIO
	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill, Alignment
	from openpyxl.utils import get_column_letter
	from frappe.utils.file_manager import save_file
	from attendance_policy.tasks import run_month_end_process

	period_end = getdate(period_end)
	if period_end != get_last_day(period_end):
		frappe.throw(_("Period end must be the last day of the month ({0})").format(get_last_day(period_end)))

	res = run_month_end_process(period_end, dry_run=True, triggered_by="Dry Run Export")
	details = res.get("details") or []

	wb = Workbook()
	ws = wb.active
	ws.title = "Dry Run"
	headers = ["Employee", "Employee Name", "Late Days", "From Leave", "From Salary (Days)", "Salary Amount", "Waived by OT (Days)", "Net OT (Minutes)", "Logs"]
	ws.append(headers)
	for cell in ws[1]:
		cell.fill = PatternFill("solid", fgColor="1F4E78")
		cell.font = Font(bold=True, color="FFFFFF")
		cell.alignment = Alignment(horizontal="center")
	for row in details:
		ws.append([
			row.get("employee"),
			row.get("employee_name"),
			flt(row.get("late_days") or 0),
			flt(row.get("from_leave") or 0),
			flt(row.get("from_salary") or 0),
			flt(row.get("salary_amount") or 0),
			flt(row.get("waived_count") or 0),
			cint(row.get("net_overtime_minutes") or 0),
			cint(row.get("logs") or 0),
		])
	for col_idx, h in enumerate(headers, start=1):
		max_len = len(str(h))
		for col in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
			for cell in col:
				if cell.value is not None:
					max_len = max(max_len, len(str(cell.value)))
		ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 35)
	ws.freeze_panes = "A2"

	buf = BytesIO()
	wb.save(buf)
	fname = f"Month_End_Dry_Run_{period_end}.xlsx"
	file_doc = save_file(fname, buf.getvalue(), "Attendance Policy Settings", "Attendance Policy Settings", is_private=1)
	return file_doc.file_url


@frappe.whitelist()
def generate_monthly_attendance_report(month=None, company=None, force=0):
	"""Manual button wrapper for generating monthly attendance report."""
	frappe.only_for(["HR Manager", "System Manager"])
	from attendance_policy.monthly_report import generate_monthly_attendance_report as _gen
	return _gen(month=month, company=company, force=force, generated_by=frappe.session.user)


@frappe.whitelist()
def reevaluate_attendance(from_date, to_date):
	"""Recompute existing Late Arrival Log rows in a date range using current rules."""
	frappe.only_for(["HR Manager", "System Manager"])
	from frappe.utils import getdate, flt, cint
	from attendance_policy.tasks import (
		settings as _settings,
		get_employee_timing,
		evaluate_attendance,
		truncate_to_minute,
		compute_assumed_out_time,
	)

	s = _settings()
	start = getdate(from_date)
	end = getdate(to_date)
	if end < start:
		frappe.throw("To Date must be after From Date")

	rows = frappe.get_all(
		"Late Arrival Log",
		filters={"attendance_date": ["between", [start, end]]},
		fields=["name", "employee", "attendance_date", "status", "deduction_entry", "arrival_time", "exit_time", "in_time_used", "out_time_used", "auto_out_assumed"],
		order_by="attendance_date asc",
	)

	updated = skipped = 0
	for r in rows:
		if r.status == "Processed" or r.deduction_entry:
			skipped += 1
			continue
		timing_cfg = get_employee_timing(r.employee, s)
		# Use current employee timing as source of truth for re-evaluation.
		in_time = truncate_to_minute(timing_cfg.get("in_time") or r.in_time_used)
		out_time = truncate_to_minute(timing_cfg.get("out_time") or r.out_time_used)
		timing = {
			"in_time": in_time,
			"out_time": out_time,
			"overtime_allowed": timing_cfg.get("overtime_allowed"),
			"overtime_until": timing_cfg.get("overtime_until"),
		}

		assumed_out = None
		assumed_source = None
		last_out = r.exit_time
		# If exit is missing OR was previously auto-assumed, recompute assumption
		if r.arrival_time and (not last_out or cint(r.auto_out_assumed)):
			# only auto-assume when there is no real out punch
			has_real_out = last_out and not cint(r.auto_out_assumed)
			if not has_real_out:
				assumed_out, assumed_source = compute_assumed_out_time(r.employee, r.attendance_date, timing, s)
				if assumed_out:
					last_out = assumed_out
				elif cint(r.auto_out_assumed):
					# previously auto-assumed but no longer eligible (e.g. current day) -> clear
					last_out = None

		metrics = evaluate_attendance(r.arrival_time, last_out, timing, s)
		auto_assumed = 1 if (assumed_out and (not r.exit_time or cint(r.auto_out_assumed))) else 0
		if auto_assumed:
			metrics["last_out_min"] = assumed_out
		frappe.db.set_value("Late Arrival Log", r.name, {
			"attendance_status": metrics["attendance_status"],
			"grade": metrics.get("grade"),
			"deduction_days": flt(metrics.get("deduction_days") or 0),
			"late_minutes": cint(metrics.get("late_minutes") or 0),
			"overtime_minutes": cint(metrics.get("overtime_minutes") or 0),
			"overtime_offset_minutes": cint(metrics.get("overtime_offset_minutes") or 0),
			"net_overtime_minutes": cint(metrics.get("net_overtime_minutes") or 0),
			"in_time_used": metrics.get("in_time_used"),
			"out_time_used": metrics.get("out_time_used"),
			"exit_time": metrics.get("last_out_min"),
			"auto_out_assumed": auto_assumed,
			"auto_out_source": assumed_source if auto_assumed else None,
		}, update_modified=False)
		updated += 1

	frappe.db.commit()
	return {"total": len(rows), "updated": updated, "skipped": skipped}
