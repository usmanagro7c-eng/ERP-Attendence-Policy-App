import json
import frappe
from frappe.utils import getdate, add_days, get_first_day, get_last_day
from attendance_policy.tests.test_attendance_policy import TestAttendancePolicy


class TestMonthlyAttendanceReport(TestAttendancePolicy):
	def test_leave_working_days_excludes_sunday_and_holiday_and_boundary(self):
		from attendance_policy.monthly_report import _leave_working_days, _get_holiday_dates
		emp = self.create_employee("TAP_MRLeave")
		# leave crosses month boundary: Jan 30 to Feb 2 (Feb 1 is Sunday in 2026? 2026-02-01 is Sunday)
		# Use a known range: 2026-04-30 (Thu) to 2026-05-03 (Sun) - crosses boundary, includes Sunday
		leave = frappe._dict({
			"name": "TEST-LA-1",
			"leave_type": "Casual Leave",
			"from_date": "2026-04-30",
			"to_date": "2026-05-03",
			"half_day": 0,
			"half_day_date": None,
			"status": "Approved",
			"description": "test",
		})
		hl, holiday_dates = _get_holiday_dates(emp, "2026-05-01", "2026-05-31")
		# add a holiday on 2026-05-02
		holiday_dates.add((getdate("2026-05-02"), 0, "Holiday"))
		days, worked, excluded = _leave_working_days(emp, leave, "2026-05-01", "2026-05-31", holiday_dates)
		# May 1 counted, May 2 holiday excluded, May 3 Sunday excluded
		self.assertEqual(days, 1.0)
		self.assertEqual([x["date"] for x in worked], ["2026-05-01"])
		excluded_dates = {x["date"] for x in excluded}
		self.assertIn("2026-05-02", excluded_dates)
		self.assertIn("2026-05-03", excluded_dates)

	def test_half_day_leave_counts_point_five(self):
		from attendance_policy.monthly_report import _leave_working_days
		emp = self.create_employee("TAP_MRHalf")
		leave = frappe._dict({
			"name": "TEST-LA-2",
			"leave_type": "Casual Leave",
			"from_date": "2026-06-10",
			"to_date": "2026-06-10",
			"half_day": 1,
			"half_day_date": "2026-06-10",
			"status": "Approved",
			"description": "half",
		})
		days, worked, excluded = _leave_working_days(emp, leave, "2026-06-01", "2026-06-30", set())
		self.assertEqual(days, 0.5)

	def test_report_generation_idempotent_and_snapshot_locked(self):
		from attendance_policy.monthly_report import generate_monthly_attendance_report, collect_monthly_report
		month = "2026-11-01"
		# create some data
		emp = self.create_employee("TAP_MRGen")
		frappe.get_doc({"doctype":"Employee Checkin","employee":emp,"time":"2026-11-02 09:20:00","log_type":"IN"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype":"Employee Checkin","employee":emp,"time":"2026-11-02 18:00:00","log_type":"OUT"}).insert(ignore_permissions=True)
		from attendance_policy.tasks import daily_job
		daily_job(date="2026-11-02")
		r1 = generate_monthly_attendance_report(month=month, company=self.company, force=0, generated_by="Test")
		r2 = generate_monthly_attendance_report(month=month, company=self.company, force=0, generated_by="Test")
		self.assertEqual(r1["name"], r2["name"])  # same record updated
		doc = frappe.get_doc("Monthly Attendance Report", r1["name"])
		self.assertEqual(doc.verification_status, "Matched")
		# lock
		from attendance_policy.monthly_report import lock_monthly_attendance_report
		lock_monthly_attendance_report(doc.name)
		doc.reload()
		self.assertEqual(doc.status, "Locked")
		snap = doc.summary_json
		# running again without force returns locked
		r3 = generate_monthly_attendance_report(month=month, company=self.company, force=0, generated_by="Test")
		self.assertEqual(r3["name"], doc.name)
		doc.reload()
		self.assertEqual(doc.summary_json, snap)
		# force creates new version
		r4 = generate_monthly_attendance_report(month=month, company=self.company, force=1, generated_by="Test")
		self.assertNotEqual(r4["name"], doc.name)
		doc2 = frappe.get_doc("Monthly Attendance Report", r4["name"])
		self.assertEqual(doc2.previous_report, doc.name)
		self.assertEqual(doc2.version_no, doc.version_no + 1)

	def test_report_totals_equal_details_and_excel_sheets(self):
		from attendance_policy.monthly_report import generate_monthly_attendance_report
		from io import BytesIO
		from openpyxl import load_workbook
		month = "2026-12-01"
		emp = self.create_employee("TAP_MRSheets")
		frappe.get_doc({"doctype":"Employee Checkin","employee":emp,"time":"2026-12-02 09:30:00","log_type":"IN"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype":"Employee Checkin","employee":emp,"time":"2026-12-02 18:00:00","log_type":"OUT"}).insert(ignore_permissions=True)
		from attendance_policy.tasks import daily_job
		daily_job(date="2026-12-02")
		r = generate_monthly_attendance_report(month=month, company=self.company, force=1, generated_by="Test")
		doc = frappe.get_doc("Monthly Attendance Report", r["name"])
		data = json.loads(doc.summary_json)
		# totals match
		from attendance_policy.monthly_report import verify_report
		status, msg = verify_report(data)
		self.assertEqual(status, "Matched")
		self.assertEqual(doc.verification_status, "Matched")
		# excel has required sheets
		f = frappe.get_doc("File", {"file_url": doc.excel_file})
		wb = load_workbook(BytesIO(f.get_content()))
		for name in ["Summary", "Leave Detail", "Late & Deduction Proof", "Overtime Proof", "Raw Check-ins", "Rules Used"]:
			self.assertIn(name, wb.sheetnames)
		# pdf exists
		self.assertTrue(doc.pdf_file)

	def test_report_no_data_month(self):
		from attendance_policy.monthly_report import generate_monthly_attendance_report
		# use a month with no checkins/logs for an isolated company filter by creating no data
		r = generate_monthly_attendance_report(month="2030-01-01", company=self.company, force=1, generated_by="Test")
		doc = frappe.get_doc("Monthly Attendance Report", r["name"])
		self.assertEqual(doc.verification_status, "Matched")
		self.assertTrue(doc.excel_file)
		self.assertTrue(doc.pdf_file)

	def test_mismatch_warning(self):
		from attendance_policy.monthly_report import verify_report
		data = {
			"totals": {"late_days": 9, "absent_days": 0, "leave_days": 0, "leave_deduction_days": 0, "salary_deduction_days": 0, "salary_deduction_amount": 0, "net_overtime_minutes": 0, "late_minutes": 0},
			"summary_rows": [{"late_days": 1, "absent_days": 0, "leave_days_excl_holidays": 0, "leave_deduction_days": 0, "salary_deduction_days": 0, "salary_deduction_amount": 0, "net_overtime_minutes": 0, "late_minutes": 0}],
			"late_proof": [{"attendance_status": "Late"}],
		}
		status, msg = verify_report(data)
		self.assertEqual(status, "Mismatch")
		self.assertIn("Late days", msg)
