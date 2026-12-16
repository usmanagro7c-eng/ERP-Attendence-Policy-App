import frappe
from datetime import datetime, time as dtime
from frappe import _
from frappe.utils import (
	cint,
	escape_html,
	flt,
	format_time,
	get_first_day,
	get_last_day,
	get_time,
	getdate,
	now_datetime,
	today,
)


def settings():
	return frappe.get_single("Attendance Policy Settings")


def _to_time(value, fallback=None):
	if value is None or value == "":
		if fallback is None:
			return None
		return get_time(fallback)
	return get_time(value)


def truncate_to_minute(value):
	"""Drop seconds/microseconds. Accepts datetime/time/timedelta/str.

	Always returns datetime.time (or None).
	"""
	if value is None:
		return None
	if hasattr(value, "total_seconds"):
		# timedelta from Frappe Time field
		total = int(value.total_seconds())
		h = (total // 3600) % 24
		m = (total % 3600) // 60
		return dtime(h, m)
	if isinstance(value, datetime):
		return dtime(value.hour, value.minute)
	t = get_time(value)
	return dtime(t.hour, t.minute)


def _time_to_minutes(value):
	t = truncate_to_minute(value)
	return t.hour * 60 + t.minute


def _minutes_to_time(minutes):
	minutes = max(0, int(minutes)) % (24 * 60)
	return dtime(minutes // 60, minutes % 60)


def format_hhmm(value):
	t = truncate_to_minute(value)
	if not t:
		return ""
	return t.strftime("%H:%M")


def minutes_to_hhmm(minutes):
	if minutes is None:
		return ""
	minutes = int(minutes)
	sign = "-" if minutes < 0 else ""
	m = abs(minutes)
	return f"{sign}{m // 60:02d}:{m % 60:02d}"


def compute_required_minutes(in_time, out_time):
	a = truncate_to_minute(in_time)
	b = truncate_to_minute(out_time)
	if not a or not b:
		return None
	diff = (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)
	return diff if diff >= 0 else None


def compute_worked_minutes(arrival_time, exit_time):
	a = truncate_to_minute(arrival_time)
	b = truncate_to_minute(exit_time)
	if not a or not b:
		return None
	diff = (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)
	return diff if diff >= 0 else None


def get_exempt_employees(s=None):
	"""Returns set of employee docnames exempted from attendance policy rules."""
	if not s:
		s = settings()
	exempt = set()
	for row in getattr(s, "exempt_employees", []) or []:
		if row.employee:
			exempt.add(row.employee.strip())
	return exempt


def get_employee_timing(employee, s=None):
	"""Return effective timing for an employee.

	Returns dict: in_time, out_time, overtime_allowed, overtime_until, source.
	Employees without a timing row use global defaults.
	"""
	if not s:
		s = settings()

	office_in = truncate_to_minute(_to_time(getattr(s, "office_in_time", None) or getattr(s, "arrival_cutoff", None) or "09:00:00"))
	office_out = truncate_to_minute(_to_time(getattr(s, "office_out_time", None) or getattr(s, "default_out_time", None) or "18:00:00"))
	# Late/deduction base remains arrival_cutoff for backward compat (separate from office hours).
	default_in = truncate_to_minute(_to_time(getattr(s, "arrival_cutoff", None) or office_in or "09:00:00"))
	default_out = truncate_to_minute(_to_time(getattr(s, "default_out_time", None) or office_out or "18:00:00"))
	default_ot_allowed = cint(getattr(s, "default_overtime_allowed", 0))
	default_ot_until = truncate_to_minute(_to_time(getattr(s, "default_overtime_until", None))) if default_ot_allowed and getattr(s, "default_overtime_until", None) else None

	for row in getattr(s, "employee_timings", []) or []:
		if (row.employee or "").strip() != (employee or "").strip():
			continue
		in_time = truncate_to_minute(_to_time(row.in_time, default_in))
		out_time = truncate_to_minute(_to_time(row.out_time, default_out))
		overtime_allowed = cint(getattr(row, "overtime_allowed", 0))
		overtime_until = truncate_to_minute(_to_time(row.overtime_until)) if overtime_allowed and row.overtime_until else None
		return {
			"employee": employee,
			"in_time": in_time,
			"out_time": out_time,
			"overtime_allowed": bool(overtime_allowed and overtime_until),
			"overtime_until": overtime_until if overtime_allowed else None,
			"source": "Employee Timing",
			"office_in_time": office_in,
			"office_out_time": office_out,
		}

	return {
		"employee": employee,
		"in_time": default_in,
		"out_time": default_out,
		"overtime_allowed": bool(default_ot_allowed and default_ot_until),
		"overtime_until": default_ot_until if default_ot_allowed else None,
		"source": "Global Default",
		"office_in_time": office_in,
		"office_out_time": office_out,
	}


def get_grade_offsets(s):
	"""Minute offsets from arrival_cutoff for each grade boundary."""
	arrival = _time_to_minutes(_to_time(getattr(s, "arrival_cutoff", None) or "09:00:00"))
	grade1_end = _time_to_minutes(_to_time(getattr(s, "grade1_end", None) or "10:00:00"))
	grade2_end = _time_to_minutes(_to_time(getattr(s, "grade2_end", None) or "11:00:00"))
	second_half = _time_to_minutes(_to_time(getattr(s, "second_half_cutoff", None) or "13:30:00"))

	def diff(end):
		d = end - arrival
		return d if d > 0 else 0

	return {
		"grade1": diff(grade1_end),
		"grade2": diff(grade2_end),
		"full_day": diff(second_half),
	}


def grade_from_late_minutes(late_minutes, s):
	"""Return (grade, deduction_days) for an already-computed late-minute count.

	Used by both arrival-based grading and overtime-adjusted (effective late) grading.
	"""
	late_minutes = cint(late_minutes)
	if late_minutes <= 0:
		return None, 0

	offsets = get_grade_offsets(s)
	full_day_deduction = flt(s.full_day_deduction if s.full_day_deduction is not None else 1)
	if offsets["full_day"] and late_minutes >= offsets["full_day"]:
		return "Grade 3", full_day_deduction
	if offsets["grade1"] and late_minutes <= offsets["grade1"]:
		return "Grade 1", flt(s.grade1_deduction)
	if offsets["grade2"] and late_minutes <= offsets["grade2"]:
		return "Grade 2", flt(s.grade2_deduction)
	return "Grade 3", flt(s.grade3_deduction)


def get_grade(arrival, s, in_time=None):
	"""arrival: datetime.time/datetime -> (grade, deduction_days) or (None, 0)

	When in_time is provided (or resolved), grade windows are shifted relative
	to that in_time using the same durations as global settings.
	Seconds are ignored (minute precision).
	"""
	arrival_min = truncate_to_minute(arrival)
	base_in = truncate_to_minute(_to_time(in_time or getattr(s, "arrival_cutoff", None) or "09:00:00"))
	if not arrival_min or not base_in:
		return None, 0
	if arrival_min <= base_in:
		return None, 0

	late_minutes = _time_to_minutes(arrival_min) - _time_to_minutes(base_in)
	return grade_from_late_minutes(late_minutes, s)


def get_late_minutes(arrival, in_time):
	arrival_min = truncate_to_minute(arrival)
	in_min = truncate_to_minute(in_time)
	if not arrival_min or not in_min:
		return 0
	diff = _time_to_minutes(arrival_min) - _time_to_minutes(in_min)
	return max(0, diff)


def compute_overtime_minutes(out_time, timing):
	"""Compute overtime minutes for a day. Returns 0 when not allowed/no out."""
	if not out_time or not timing:
		return 0
	if not timing.get("overtime_allowed") or not timing.get("overtime_until"):
		return 0
	out_min = truncate_to_minute(out_time)
	out_limit = truncate_to_minute(timing["out_time"])
	until = truncate_to_minute(timing["overtime_until"])
	if not out_min or not out_limit or not until:
		return 0
	effective_out = min(_time_to_minutes(out_min), _time_to_minutes(until))
	return max(0, effective_out - _time_to_minutes(out_limit))


def compute_assumed_out_time(employee, date, timing, s):
	"""Return (assumed_out_time, source) for missing OUT punch, or (None, None)."""
	if not cint(getattr(s, "auto_handle_missing_out", 0)):
		return None, None
	# Don't assume OUT for current/future day (employee may still punch OUT)
	if getdate(date) >= getdate(today()):
		return None, None
	lookback = cint(getattr(s, "missing_out_lookback_days", 7) or 7)
	lookback = max(1, min(lookback, 30))
	rows = frappe.get_all(
		"Late Arrival Log",
		filters={
			"employee": employee,
			"attendance_date": ["<", getdate(date)],
			"exit_time": ["is", "set"],
		},
		fields=["attendance_date", "exit_time", "auto_out_assumed"],
		order_by="attendance_date desc",
		limit_page_length=lookback * 3,
	)
	valid = []
	for r in rows:
		if r.auto_out_assumed:
			continue
		et = truncate_to_minute(r.exit_time)
		if not et:
			continue
		# ignore 23:59 auto checkout
		if et.hour == 23 and et.minute == 59:
			continue
		valid.append(_time_to_minutes(et))
		if len(valid) >= lookback:
			break
	if valid:
		avg = int(round(sum(valid) / len(valid)))
		return _minutes_to_time(avg), f"avg_last_{len(valid)}_days"
	# fallback to scheduled out
	out_time = truncate_to_minute(timing.get("out_time")) if timing else None
	if out_time:
		return out_time, "scheduled_out"
	return None, None


def evaluate_attendance(arrival, last_out, timing, s):
	"""Return computed attendance metrics for a single employee/day.

	Overtime reduces late minutes before grading:
	- effective_late = max(0, late_minutes - overtime_minutes)
	- grade/deduction are computed from effective_late
	- if late is fully covered, status is "Covered by Overtime" with 0 deduction
	- if partially covered, status remains "Late" with reduced grade/deduction
	"""
	in_time = truncate_to_minute(timing["in_time"])
	out_time = truncate_to_minute(timing["out_time"])
	arrival_min = truncate_to_minute(arrival)
	last_out_min = truncate_to_minute(last_out) if last_out else None

	late_minutes = get_late_minutes(arrival_min, in_time) if arrival_min else 0
	overtime_minutes = compute_overtime_minutes(last_out_min, timing)
	overtime_offset_minutes = 0
	net_overtime_minutes = 0
	attendance_status = "On Time"
	grade = None
	deduction_days = 0
	waived = False

	if not arrival_min:
		attendance_status = "Absent"
	elif late_minutes <= 0:
		attendance_status = "On Time"
		net_overtime_minutes = overtime_minutes
	else:
		overtime_offset_minutes = min(overtime_minutes, late_minutes)
		effective_late_minutes = max(0, late_minutes - overtime_minutes)
		net_overtime_minutes = max(0, overtime_minutes - late_minutes)
		grade, deduction_days = grade_from_late_minutes(effective_late_minutes, s)
		if effective_late_minutes <= 0:
			attendance_status = "Covered by Overtime"
			deduction_days = 0
			grade = None
			waived = True
		else:
			attendance_status = "Late"
			waived = False

	return {
		"in_time_used": in_time,
		"out_time_used": out_time,
		"arrival_min": arrival_min,
		"last_out_min": last_out_min,
		"late_minutes": late_minutes,
		"grade": grade,
		"deduction_days": flt(deduction_days),
		"overtime_minutes": overtime_minutes,
		"overtime_offset_minutes": overtime_offset_minutes,
		"net_overtime_minutes": net_overtime_minutes,
		"attendance_status": attendance_status,
		"waived": waived,
	}


def is_holiday(employee, date):
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	hl = get_holiday_list_for_employee(employee, raise_exception=False)
	return bool(hl and frappe.db.exists("Holiday", {"parent": hl, "holiday_date": getdate(date)}))


def on_leave(employee, date, check_half_day=False):
	"""Returns True if employee is on approved leave.
	If check_half_day=True, returns tuple: (is_on_leave, is_half_day)
	"""
	filters = {
		"employee": employee,
		"docstatus": 1,
		"status": "Approved",
		"from_date": ["<=", date],
		"to_date": [">=", date],
	}
	leaves = frappe.get_all("Leave Application", filters=filters, fields=["name", "half_day", "half_day_date"])
	if not leaves:
		return (False, False) if check_half_day else False

	is_half = any(
		l.half_day and (not l.half_day_date or getdate(l.half_day_date) == getdate(date)) for l in leaves
	)
	if check_half_day:
		return True, is_half
	return True



def is_holiday_company_wide(date):
	return getdate(date).weekday() == 6  # Sunday


def _get_checkins_for_employee(employee, date, s):
	start_dt = datetime.combine(getdate(date), dtime.min)
	end_dt = datetime.combine(getdate(date), dtime.max)
	checkin_filters = {
		"employee": employee,
		"time": ["between", [start_dt, end_dt]],
	}
	if not getattr(s, "include_skip_auto_attendance_checkins", 1):
		checkin_filters["skip_auto_attendance"] = 0
	return frappe.get_all(
		"Employee Checkin",
		filters=checkin_filters,
		fields=["name", "employee", "employee_name", "time", "log_type", "device_id"],
		order_by="time asc",
	)


def _is_auto_checkout_placeholder(log):
	"""True for system-generated auto checkout (not a real employee punch)."""
	if not log:
		return False
	device = str((log.get("device_id") if isinstance(log, dict) else getattr(log, "device_id", "")) or "").strip().upper()
	log_type = str((log.get("log_type") if isinstance(log, dict) else getattr(log, "log_type", "")) or "").strip().upper()
	if log_type == "OUT" and device == "AUTO":
		return True
	t = log.get("time") if isinstance(log, dict) else getattr(log, "time", None)
	if t:
		tt = t.time() if hasattr(t, "time") and callable(getattr(t, "time")) else t
		try:
			if tt.hour == 23 and tt.minute == 59:
				return True
		except Exception:
			pass
	return False


def _extract_first_last(ls):
	if not ls:
		return None, None
	in_logs = [l for l in ls if l.log_type == "IN"]
	out_logs = [l for l in ls if l.log_type == "OUT" and not _is_auto_checkout_placeholder(l)]
	first_log = in_logs[0] if in_logs else ls[0]
	last_log = out_logs[-1] if out_logs else None
	# fallback: if no real OUT, do NOT use AUTO placeholder as last punch
	if not last_log:
		# keep last_log None so missing-out logic can apply
		pass
	if last_log and last_log.time <= first_log.time and len(ls) > 1:
		last_candidates = [l for l in ls if l.time > first_log.time and not _is_auto_checkout_placeholder(l)]
		last_log = last_candidates[-1] if last_candidates else None
	first = first_log.time if first_log else None
	last = last_log.time if last_log else None
	return first, last


def _get_existing_log(employee, date):
	name = frappe.db.get_value("Late Arrival Log", {"employee": employee, "attendance_date": getdate(date)}, "name")
	return frappe.get_doc("Late Arrival Log", name) if name else None


def _upsert_daily_log(*, employee, date, emp_details, arrival, last_out, timing, metrics, attendance_status, status="Pending", exempt_reason=None):
	"""Create/update the daily log for a pending day. Does not touch processed logs."""
	existing = _get_existing_log(employee, date)
	# Never overwrite a processed log (month-end has already acted).
	if existing and existing.status == "Processed":
		# But if arrival/out changed on a processed non-deduction row, leave it alone.
		return existing

	values = {
		"employee": employee,
		"employee_name": emp_details.employee_name or employee,
		"department": getattr(emp_details, "department", None),
		"attendance_date": getdate(date),
		"arrival_time": metrics.get("arrival_min"),
		"exit_time": metrics.get("last_out_min"),
		"auto_out_assumed": cint(metrics.get("auto_out_assumed") or 0),
		"auto_out_source": metrics.get("auto_out_source"),
		"in_time_used": metrics.get("in_time_used"),
		"out_time_used": metrics.get("out_time_used"),
		"late_minutes": cint(metrics.get("late_minutes") or 0),
		"overtime_minutes": cint(metrics.get("overtime_minutes") or 0),
		"overtime_offset_minutes": cint(metrics.get("overtime_offset_minutes") or 0),
		"net_overtime_minutes": cint(metrics.get("net_overtime_minutes") or 0),
		"attendance_status": attendance_status,
		"grade": metrics.get("grade"),
		"deduction_days": flt(metrics.get("deduction_days") or 0),
		"status": status,
	}

	# Normalize non-deductible statuses
	if attendance_status in ("On Time", "Absent", "On Leave", "Exempt", "Covered by Overtime"):
		values["grade"] = None
		values["deduction_days"] = 0
		values["deduction_entry"] = None

	if existing:
		existing.update(values)
		existing.save(ignore_permissions=True)
		return existing

	doc = frappe.get_doc({"doctype": "Late Arrival Log", **values})
	doc.insert(ignore_permissions=True)
	return doc


def _delete_pending_log(employee, date):
	name = frappe.db.get_value(
		"Late Arrival Log", {"employee": employee, "attendance_date": getdate(date), "status": "Pending"}, "name"
	)
	if name:
		frappe.delete_doc("Late Arrival Log", name, ignore_permissions=True, force=True)


# ---------------- Daily Job ----------------
def daily_job(date=None):
	s = settings()
	date = getdate(date or today())
	start_dt = datetime.combine(date, dtime.min)
	end_dt = datetime.combine(date, dtime.max)

	checkin_filters = {"time": ["between", [start_dt, end_dt]]}
	if not getattr(s, "include_skip_auto_attendance_checkins", 1):
		checkin_filters["skip_auto_attendance"] = 0

	logs = frappe.get_all(
		"Employee Checkin",
		filters=checkin_filters,
		fields=["name", "employee", "employee_name", "time", "log_type"],
		order_by="time asc",
	)

	by = {}
	for l in logs:
		by.setdefault(l.employee, []).append(l)

	exempt_emps = get_exempt_employees(s)
	rows = []

	for emp, ls in by.items():
		try:
			process_daily_employee(emp, ls, date, s, rows, exempt_emps=exempt_emps)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Daily attendance processing failed for {emp}")

	absent = []
	absent_details = []
	if not is_holiday_company_wide(date):
		emp_filters = {"status": "Active"}
		if getattr(s, "company", None):
			emp_filters["company"] = s.company
		active_emps = frappe.get_all(
			"Employee",
			filters=emp_filters,
			fields=["name", "employee_name", "date_of_joining", "relieving_date", "department"],
		)
		for e in active_emps:
			if e.date_of_joining and getdate(e.date_of_joining) > date:
				continue
			if e.relieving_date and getdate(e.relieving_date) < date:
				continue
			if e.name in exempt_emps:
				# ensure exempt daily log exists (no checkin) for audit visibility
				_upsert_exempt_log(e, date, s)
				continue
			if e.name in by:
				continue
			if is_holiday(e.name, date):
				continue
			leave_flag = on_leave(e.name, date)
			if leave_flag:
				_upsert_leave_log(e, date, s)
				continue
			absent.append(e.employee_name or e.name)
			absent_details.append({"employee": e.name, "employee_name": e.employee_name or e.name})
			_upsert_absent_log(e, date, s)

	hab = habitual_this_month(s, date)
	send_daily_email(s, date, rows, absent, hab)
	send_employee_daily_emails(s, date, rows, absent_details)
	if s.enable_hr_notification:
		send_hr_notification(s, date, rows, absent, hab)


def _upsert_absent_log(emp_details, date, s):
	emp_name = emp_details.name if getattr(emp_details, 'name', None) else emp_details.get('name')
	timing = get_employee_timing(emp_name, s)
	metrics = {
		"in_time_used": timing["in_time"],
		"out_time_used": timing["out_time"],
		"arrival_min": None,
		"last_out_min": None,
		"late_minutes": 0,
		"overtime_minutes": 0,
		"overtime_offset_minutes": 0,
		"net_overtime_minutes": 0,
		"grade": None,
		"deduction_days": 0,
	}
	_upsert_daily_log(
		employee=emp_name,
		date=date,
		emp_details=emp_details,
		arrival=None,
		last_out=None,
		timing=timing,
		metrics=metrics,
		attendance_status="Absent",
		status="Pending",
	)


def _upsert_leave_log(emp_details, date, s):
	emp_name = emp_details.name if getattr(emp_details, 'name', None) else emp_details.get('name')
	timing = get_employee_timing(emp_name, s)
	metrics = {
		"in_time_used": timing["in_time"],
		"out_time_used": timing["out_time"],
		"arrival_min": None,
		"last_out_min": None,
		"late_minutes": 0,
		"overtime_minutes": 0,
		"overtime_offset_minutes": 0,
		"net_overtime_minutes": 0,
		"grade": None,
		"deduction_days": 0,
	}
	_upsert_daily_log(
		employee=emp_name,
		date=date,
		emp_details=emp_details,
		arrival=None,
		last_out=None,
		timing=timing,
		metrics=metrics,
		attendance_status="On Leave",
		status="Pending",
	)


def _upsert_exempt_log(emp_details, date, s, arrival=None, last_out=None, employee=None):
	emp_name = employee or (emp_details.name if getattr(emp_details, 'name', None) else (emp_details.get('name') if hasattr(emp_details, 'get') else None))
	timing = get_employee_timing(emp_name, s)
	arrival_min = truncate_to_minute(arrival) if arrival else None
	last_out_min = truncate_to_minute(last_out) if last_out else None
	metrics = {
		"in_time_used": timing["in_time"],
		"out_time_used": timing["out_time"],
		"arrival_min": arrival_min,
		"last_out_min": last_out_min,
		"late_minutes": 0,
		"overtime_minutes": 0,
		"overtime_offset_minutes": 0,
		"net_overtime_minutes": 0,
		"grade": None,
		"deduction_days": 0,
	}
	# Remove any pending non-exempt log then upsert exempt
	existing = _get_existing_log(emp_name, date)
	if existing and existing.status == "Pending" and existing.attendance_status != "Exempt":
		frappe.delete_doc("Late Arrival Log", existing.name, ignore_permissions=True, force=True)
		existing = None
	_upsert_daily_log(
		employee=emp_name,
		date=date,
		emp_details=emp_details,
		arrival=arrival_min,
		last_out=last_out_min,
		timing=timing,
		metrics=metrics,
		attendance_status="Exempt",
		status="Pending",
	)


def process_daily_employee(emp, ls, date, s, rows, exempt_emps=None):
	date = getdate(date)
	emp_details = frappe.db.get_value(
		"Employee",
		emp,
		["status", "company", "date_of_joining", "relieving_date", "employee_name", "department"],
		as_dict=True,
	)
	if not emp_details or emp_details.status != "Active":
		return
	if getattr(s, "company", None) and emp_details.company and emp_details.company != s.company:
		return
	if emp_details.date_of_joining and getdate(emp_details.date_of_joining) > date:
		return
	if emp_details.relieving_date and getdate(emp_details.relieving_date) < date:
		return

	first, last = _extract_first_last(ls)
	if not first:
		return

	if exempt_emps is None:
		exempt_emps = get_exempt_employees(s)

	timing = get_employee_timing(emp, s)

	if emp in exempt_emps:
		_upsert_exempt_log(emp_details, date, s, arrival=first, last_out=last, employee=emp)
		rows.append({
			"employee": emp,
			"employee_name": emp_details.employee_name or ls[0].employee_name,
			"first": first,
			"last": last,
			"grade": None,
			"attendance_status": "Exempt",
			"late_minutes": 0,
			"overtime_minutes": 0,
			"overtime_offset_minutes": 0,
			"net_overtime_minutes": 0,
			"in_time_used": timing["in_time"],
		})
		return

	has_leave, is_half_day = on_leave(emp, date, check_half_day=True)
	skip_due_to_half_day = is_half_day and s.skip_morning_late_if_half_day_leave

	if is_holiday(emp, date):
		# no log needed for holiday
		_delete_pending_log(emp, date)
		return

	if has_leave and not skip_due_to_half_day:
		_upsert_leave_log(emp_details, date, s)
		rows.append({
			"employee": emp,
			"employee_name": emp_details.employee_name or ls[0].employee_name,
			"first": first,
			"last": last,
			"grade": None,
			"attendance_status": "On Leave",
			"late_minutes": 0,
			"overtime_minutes": 0,
			"overtime_offset_minutes": 0,
			"net_overtime_minutes": 0,
			"in_time_used": timing["in_time"],
		})
		return

	# Evaluate attendance (including overtime)
	assumed_out = None
	assumed_source = None
	if first and not last:
		assumed_out, assumed_source = compute_assumed_out_time(emp, date, timing, s)
	metrics = evaluate_attendance(first, last or assumed_out, timing, s)
	if assumed_out and not last:
		metrics["auto_out_assumed"] = 1
		metrics["auto_out_source"] = assumed_source
		metrics["assumed_out_time"] = assumed_out
		# exit_time in log represents assumed value (flagged)
		metrics["last_out_min"] = assumed_out
	else:
		metrics["auto_out_assumed"] = 0
		metrics["auto_out_source"] = None
		metrics["assumed_out_time"] = None

	# Half-day approved morning leave: skip morning late grading but still record OT/attendance
	if skip_due_to_half_day and metrics["late_minutes"] > 0:
		# Do not mark as late; keep OT if any
		metrics["late_minutes"] = 0
		metrics["grade"] = None
		metrics["deduction_days"] = 0
		metrics["overtime_offset_minutes"] = 0
		metrics["net_overtime_minutes"] = metrics["overtime_minutes"]
		metrics["attendance_status"] = "On Time"
		metrics["waived"] = False

	attendance_status = metrics["attendance_status"]
	existing = _get_existing_log(emp, date)
	if existing and existing.status == "Processed":
		# Don't rewrite processed logs
		rows.append(_row_from_metrics(emp_details.employee_name or ls[0].employee_name, first, last, timing, metrics, employee=emp))
		return

	# Upsert for all statuses so the day is auditable
	_upsert_daily_log(
		employee=emp,
		date=date,
		emp_details=emp_details,
		arrival=first,
		last_out=last,
		timing=timing,
		metrics=metrics,
		attendance_status=attendance_status,
		status="Pending",
	)

	rows.append(_row_from_metrics(emp_details.employee_name or ls[0].employee_name, first, last, timing, metrics, employee=emp))


def _row_from_metrics(name, first, last, timing, metrics, employee=None):
	return {
		"employee": employee,
		"employee_name": name,
		"first": first,
		"last": last,
		"grade": metrics.get("grade"),
		"attendance_status": metrics.get("attendance_status"),
		"late_minutes": cint(metrics.get("late_minutes") or 0),
		"overtime_minutes": cint(metrics.get("overtime_minutes") or 0),
		"overtime_offset_minutes": cint(metrics.get("overtime_offset_minutes") or 0),
		"net_overtime_minutes": cint(metrics.get("net_overtime_minutes") or 0),
		"in_time_used": timing.get("in_time") if timing else None,
	}


def recompute_pending_log(doc, s=None):
	"""Recompute a pending Late Arrival Log using final OUT/checkin data."""
	if not s:
		s = settings()
	if not doc or doc.status != "Pending":
		return doc
	if not doc.employee or not doc.attendance_date:
		return doc

	emp_details = frappe.db.get_value(
		"Employee",
		doc.employee,
		["status", "company", "date_of_joining", "relieving_date", "employee_name", "department"],
		as_dict=True,
	)
	if not emp_details:
		return doc

	timing = get_employee_timing(doc.employee, s)
	ls = _get_checkins_for_employee(doc.employee, doc.attendance_date, s)
	first, last = _extract_first_last(ls)
	if not first:
		# No checkin evidence; keep as-is unless it was a synthetic absent/on-leave/exempt
		return doc

	exempt_emps = get_exempt_employees(s)
	if doc.employee in exempt_emps:
		_upsert_exempt_log(emp_details, doc.attendance_date, s, arrival=first, last_out=last, employee=doc.employee)
		return _get_existing_log(doc.employee, doc.attendance_date)

	has_leave, is_half_day = on_leave(doc.employee, doc.attendance_date, check_half_day=True)
	skip_due_to_half_day = is_half_day and s.skip_morning_late_if_half_day_leave
	if has_leave and not skip_due_to_half_day:
		_upsert_leave_log(emp_details, doc.attendance_date, s)
		return _get_existing_log(doc.employee, doc.attendance_date)

	assumed_out = None
	assumed_source = None
	if first and not last:
		assumed_out, assumed_source = compute_assumed_out_time(doc.employee, doc.attendance_date, timing, s)
	metrics = evaluate_attendance(first, last or assumed_out, timing, s)
	if assumed_out and not last:
		metrics["auto_out_assumed"] = 1
		metrics["auto_out_source"] = assumed_source
		metrics["assumed_out_time"] = assumed_out
		metrics["last_out_min"] = assumed_out
	else:
		metrics["auto_out_assumed"] = 0
		metrics["auto_out_source"] = None
	if skip_due_to_half_day and metrics["late_minutes"] > 0:
		metrics["late_minutes"] = 0
		metrics["grade"] = None
		metrics["deduction_days"] = 0
		metrics["overtime_offset_minutes"] = 0
		metrics["net_overtime_minutes"] = metrics["overtime_minutes"]
		metrics["attendance_status"] = "On Time"
		metrics["waived"] = False

	_upsert_daily_log(
		employee=doc.employee,
		date=doc.attendance_date,
		emp_details=emp_details,
		arrival=first,
		last_out=last,
		timing=timing,
		metrics=metrics,
		attendance_status=metrics["attendance_status"],
		status="Pending",
	)
	return _get_existing_log(doc.employee, doc.attendance_date)


def recompute_pending_logs_for_period(period_end, s=None):
	"""Recompute all pending logs up to period_end so OT/OUT is final."""
	if not s:
		s = settings()
	logs = frappe.get_all(
		"Late Arrival Log",
		filters={"status": "Pending", "attendance_date": ["<=", getdate(period_end)]},
		fields=["name"],
		order_by="attendance_date asc",
	)
	for l in logs:
		try:
			doc = frappe.get_doc("Late Arrival Log", l.name)
			recompute_pending_log(doc, s=s)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Failed to recompute pending log {l.name}")



def on_employee_checkin_insert(doc, method=None):
	"""Real-time grading triggered whenever an Employee Checkin is inserted."""
	try:
		s = settings()
		if not getattr(s, "enable_realtime_grading", 1):
			return
		if not doc.employee or not doc.time:
			return

		# Check if skip_auto_attendance checkins should be processed
		if getattr(doc, "skip_auto_attendance", 0) and not getattr(s, "include_skip_auto_attendance_checkins", 1):
			return

		date = getdate(doc.time)
		process_single_employee_realtime(doc.employee, date, s)
	except Exception:
		frappe.log_error(title=f"Real-time late grading failed for {doc.get('employee')}")


def process_single_employee_realtime(emp, date, s=None):
	"""Evaluates a single employee's checkins for a given date in real-time."""
	if not s:
		s = settings()

	exempt_emps = get_exempt_employees(s)
	ls = _get_checkins_for_employee(emp, date, s)
	if not ls:
		return

	rows = []
	process_daily_employee(emp, ls, date, s, rows, exempt_emps=exempt_emps)


def habitual_this_month(s, date):
	threshold = cint(s.habitual_threshold) or 3
	return frappe.db.sql(
		"""
		select employee_name,
			count(*) c,
			sum(coalesce(grade, '') = 'Grade 1') g1,
			sum(coalesce(grade, '') = 'Grade 2') g2,
			sum(coalesce(grade, '') = 'Grade 3') g3
		from `tabLate Arrival Log`
		where attendance_date between %s and %s
		  and (attendance_status = 'Late' or (attendance_status is null and status in ('Pending','Processed')))
		  and coalesce(attendance_status, '') != 'Covered by Overtime'
		  and coalesce(grade, '') in ('Grade 1','Grade 2','Grade 3')
		group by employee, employee_name having count(*) >= %s order by c desc
		""",
		(get_first_day(date), date, threshold),
		as_dict=True,
	)


@frappe.whitelist()
def get_habitual_count():
	s = settings()
	hab = habitual_this_month(s, today())
	return len(hab) if hab else 0


@frappe.whitelist()
@frappe.whitelist()
def sync_biometric_and_grade_today():
	"""Sync punches from ZKTeco (if installed) then grade today's attendance."""
	frappe.only_for(["HR Manager", "System Manager"])
	sync_result = {"status": "skipped", "created": 0, "skipped_duplicate": 0, "errors": []}
	try:
		from zkteco_sync.zkteco_sync.sync_engine import run_sync
		sync_result = run_sync(source="manual", from_date=today(), to_date=today()) or sync_result
	except Exception as e:
		sync_result = {"status": "error", "created": 0, "skipped_duplicate": 0, "errors": [str(e)]}

	# Grade today (upsert logs) without blocking on sync errors
	graded = None
	try:
		graded = daily_job(date=today())
	except Exception as e:
		frappe.log_error(title="sync_biometric_and_grade_today: grading failed")
		return (
			f"Sync: {sync_result.get('status')} (created {sync_result.get('created', 0)}, "
			f"skipped duplicate {sync_result.get('skipped_duplicate', 0)}). "
			f"Grading failed: {frappe.utils.escape_html(str(e))}"
		)

	return (
		f"Sync: {sync_result.get('status')} (created {sync_result.get('created', 0)}, "
		f"skipped duplicate {sync_result.get('skipped_duplicate', 0)}, "
		f"auto checkouts {sync_result.get('auto_checkouts_created', 0)}). "
		f"Today graded."
	)


def get_net_overtime_hours_this_month():
	from frappe.utils import get_first_day, get_last_day
	start = get_first_day(today())
	end = get_last_day(today())
	row = frappe.db.sql(
		"""
		select coalesce(sum(coalesce(net_overtime_minutes,0)),0) as mins
		from `tabLate Arrival Log`
		where attendance_date between %s and %s
		""",
		(start, end),
		as_dict=True,
	)
	mins = flt(row[0].mins) if row else 0
	return round(mins / 60.0, 2)


def send_daily_email(s, date, rows, absent, hab=None):
	recipients = [r.strip() for r in (s.report_recipients or "").replace("\n", ",").split(",") if r.strip()]
	if not recipients:
		return
	td = "style='border:1px solid #ccc;padding:4px 8px'"
	body = [
		f"<h3>Attendance Report - {date.strftime('%A, %d %b %Y')}</h3>",
		"<table style='border-collapse:collapse'><tr>"
		+ "".join(
			f"<th {td}>{h}</th>"
			for h in ("Employee", "In Time", "Check-in", "Check-out", "Late (min)", "Grade", "OT (min)", "OT Offset", "Net OT", "Status")
		)
		+ "</tr>",
	]
	for r in sorted(rows, key=lambda x: (x.get("first") or datetime.max)):
		first = r.get("first")
		last = r.get("last")
		status = r.get("attendance_status") or ("Late" if r.get("grade") else "On Time")
		grade = r.get("grade") or ("-" if status == "On Time" else "")
		body.append(
			f"<tr>"
			f"<td {td}>{escape_html((r.get('employee_name') or ''))}</td>"
			f"<td {td}>{format_hhmm(r.get('in_time_used')) or '-'}</td>"
			f"<td {td}>{format_hhmm(first) or '-'}</td>"
			f"<td {td}>{format_hhmm(last) if last else '-'}</td>"
			f"<td {td}>{cint(r.get('late_minutes') or 0)}</td>"
			f"<td {td}>{escape_html(grade or '')}</td>"
			f"<td {td}>{cint(r.get('overtime_minutes') or 0)}</td>"
			f"<td {td}>{cint(r.get('overtime_offset_minutes') or 0)}</td>"
			f"<td {td}>{cint(r.get('net_overtime_minutes') or 0)}</td>"
			f"<td {td}>{escape_html(status)}</td>"
			f"</tr>"
		)
	body.append("</table>")
	if absent:
		body.append(f"<p><b>No check-in ({len(absent)}):</b> " + escape_html(", ".join(absent)) + "</p>")
	if hab:
		body.append(
			"<h4>Habitual late-comers this month</h4><ul>"
			+ "".join(
				f"<li>{escape_html(h.employee_name)}: {h.c} times (G1 {int(h.g1)}, G2 {int(h.g2)}, G3 {int(h.g3)})</li>"
				for h in hab
			)
			+ "</ul>"
		)
	frappe.sendmail(recipients=recipients, subject=f"Daily Attendance Report - {date}", message="".join(body))


def _employee_emails(emp):
	info = frappe.db.get_value("Employee", emp, ["company_email", "personal_email"], as_dict=True) or {}
	emails = []
	for key in ("company_email", "personal_email"):
		val = (info.get(key) or "").strip()
		if val and val.lower() not in [e.lower() for e in emails]:
			emails.append(val)
	return emails, (info.get("company_email") or "").strip(), (info.get("personal_email") or "").strip()


def _log_daily_attendance_email(*, date, employee, employee_name, company_email, personal_email, recipients, status, error_message=None):
	existing = frappe.db.get_value(
		"Daily Attendance Email Log",
		{"attendance_date": getdate(date), "employee": employee},
		"name",
	)
	if existing:
		doc = frappe.get_doc("Daily Attendance Email Log", existing)
	else:
		doc = frappe.new_doc("Daily Attendance Email Log")
		doc.attendance_date = getdate(date)
		doc.employee = employee

	doc.employee_name = employee_name
	doc.company_email = company_email or None
	doc.personal_email = personal_email or None
	doc.recipients = "\n".join(recipients) if recipients else None
	doc.status = status
	doc.error_message = (error_message or "")[:500] or None
	doc.sent_on = now_datetime() if status == "Sent" else None
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def send_employee_daily_emails(s, date, rows, absent_details):
	if not cint(getattr(s, "send_daily_attendance_to_employees", 0)):
		return

	# Build per-employee payloads (checked-in rows take precedence)
	by_emp = {}
	for r in rows:
		emp = r.get("employee")
		if not emp:
			continue
		by_emp[emp] = r
	for a in (absent_details or []):
		emp = a.get("employee")
		if not emp or emp in by_emp:
			continue
		by_emp[emp] = {
			"employee": emp,
			"employee_name": a.get("employee_name") or emp,
			"attendance_status": "Absent",
			"first": None,
			"last": None,
			"late_minutes": 0,
			"grade": None,
			"overtime_minutes": 0,
			"overtime_offset_minutes": 0,
			"net_overtime_minutes": 0,
			"in_time_used": None,
		}

	td = "style='border:1px solid #ddd;padding:6px 10px'"
	for emp, r in by_emp.items():
		employee_name = r.get("employee_name") or emp
		recipients, company_email, personal_email = _employee_emails(emp)
		if not recipients:
			try:
				_log_daily_attendance_email(
					date=date,
					employee=emp,
					employee_name=employee_name,
					company_email=company_email,
					personal_email=personal_email,
					recipients=[],
					status="No Email",
					error_message="No company_email or personal_email on Employee.",
				)
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
			continue

		# Skip if already sent for this employee+date
		already_sent = frappe.db.exists(
			"Daily Attendance Email Log",
			{"attendance_date": getdate(date), "employee": emp, "status": "Sent"},
		)
		if already_sent:
			continue

		status = r.get("attendance_status") or ("Late" if r.get("grade") else "On Time")
		grade = r.get("grade") or ("-" if status in ("On Time", "Absent", "On Leave", "Exempt") else "")
		subject = f"Your Attendance - {getdate(date).strftime('%d %b %Y')} ({status})"
		message = [
			f"<p>Dear {escape_html(employee_name)},</p>",
			f"<p>Your attendance for <b>{getdate(date).strftime('%A, %d %b %Y')}</b> is below:</p>",
			"<table style='border-collapse:collapse'>",
			f"<tr><th {td}>Status</th><td {td}>{escape_html(status)}</td></tr>",
			f"<tr><th {td}>In Time Rule</th><td {td}>{format_hhmm(r.get('in_time_used')) or '-'}</td></tr>",
			f"<tr><th {td}>Check-in</th><td {td}>{format_hhmm(r.get('first')) or '-'}</td></tr>",
			f"<tr><th {td}>Check-out</th><td {td}>{format_hhmm(r.get('last')) or '-'}</td></tr>",
			f"<tr><th {td}>Late Minutes</th><td {td}>{cint(r.get('late_minutes') or 0)}</td></tr>",
			f"<tr><th {td}>Grade</th><td {td}>{escape_html(grade or '-')}</td></tr>",
			f"<tr><th {td}>Overtime Minutes</th><td {td}>{cint(r.get('overtime_minutes') or 0)}</td></tr>",
			f"<tr><th {td}>OT Offset</th><td {td}>{cint(r.get('overtime_offset_minutes') or 0)}</td></tr>",
			f"<tr><th {td}>Net OT</th><td {td}>{cint(r.get('net_overtime_minutes') or 0)}</td></tr>",
			"</table>",
			"<p style='color:#666;font-size:12px'>This is an automated message from Attendance Policy.</p>",
		]
		try:
			frappe.sendmail(recipients=recipients, subject=subject, message="".join(message))
			_log_daily_attendance_email(
				date=date,
				employee=emp,
				employee_name=employee_name,
				company_email=company_email,
				personal_email=personal_email,
				recipients=recipients,
				status="Sent",
			)
			frappe.db.commit()
		except Exception as e:
			frappe.db.rollback()
			try:
				_log_daily_attendance_email(
					date=date,
					employee=emp,
					employee_name=employee_name,
					company_email=company_email,
					personal_email=personal_email,
					recipients=recipients,
					status="Failed",
					error_message=frappe.get_traceback() or str(e),
				)
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
			frappe.log_error(title=f"Daily attendance email failed for {emp}")


def send_hr_notification(s, date, rows, absent, hab=None):
	total_checked = len(rows)
	late_rows = [r for r in rows if r.get("attendance_status") == "Late"]
	waived_rows = [r for r in rows if r.get("attendance_status") == "Covered by Overtime"]
	g1 = sum(1 for r in late_rows if r.get("grade") == "Grade 1")
	g2 = sum(1 for r in late_rows if r.get("grade") == "Grade 2")
	g3 = sum(1 for r in late_rows if r.get("grade") == "Grade 3")
	total_late = len(late_rows)
	absent_count = len(absent)
	hab_count = len(hab) if hab else 0

	subject = f"Daily Attendance Summary - {date}"
	content = (
		f"Daily attendance for {date.strftime('%d %b %Y')}: "
		f"{total_checked} checked in, {total_late} late (G1: {g1}, G2: {g2}, G3: {g3}), "
		f"{len(waived_rows)} waived by overtime, {absent_count} absent, {hab_count} habitual late-comer(s)."
	)

	hr_managers = frappe.get_all(
		"Has Role",
		filters={"role": "HR Manager", "parenttype": "User"},
		pluck="parent",
	)
	hr_managers = list(set(hr_managers))

	for user in hr_managers:
		if not frappe.db.get_value("User", user, "enabled"):
			continue
		exists = frappe.db.exists(
			"Notification Log",
			{
				"for_user": user,
				"subject": subject,
				"document_type": "Report",
				"document_name": "Daily Attendance Summary",
			},
		)
		if not exists:
			n = frappe.new_doc("Notification Log")
			n.for_user = user
			n.type = "Alert"
			n.document_type = "Report"
			n.document_name = "Daily Attendance Summary"
			n.subject = subject
			n.email_content = content
			n.insert(ignore_permissions=True)


# ---------------- Month End ----------------
def _is_deductible_late_log(l):
	status = (l.get("attendance_status") or "").strip()
	if status == "Covered by Overtime":
		return False
	# Backward compat for old logs without attendance_status
	if not status:
		return flt(l.get("deduction_days")) > 0
	return status == "Late" and flt(l.get("deduction_days")) > 0


def _is_waived_overtime_log(l):
	return (l.get("attendance_status") or "").strip() == "Covered by Overtime"


def calculate_employee_deduction(emp, ls, period_end, s):
	"""Reusable calculation of deduction split without mutating DB."""
	deductible = [l for l in ls if _is_deductible_late_log(l)]
	waived = [l for l in ls if _is_waived_overtime_log(l)]
	total = flt(sum(flt(l.deduction_days) for l in deductible), 4)
	# waived logs have deduction_days zeroed; count waived instances as days waived
	waived_days = flt(len(waived), 4)
	net_overtime_minutes = cint(sum(cint(l.get("net_overtime_minutes") or 0) for l in ls))
	from_leave = 0.0

	if s.deduct_from_leave_first and s.casual_leave_type and total > 0:
		from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on

		bal = flt(get_leave_balance_on(emp, s.casual_leave_type, period_end))
		from_leave = min(max(bal, 0.0), total)

	from_salary = flt(total - from_leave, 4)
	base = frappe.db.get_value(
		"Salary Structure Assignment",
		{"employee": emp, "docstatus": 1, "from_date": ["<=", period_end]},
		"base",
		order_by="from_date desc",
	)
	amount = 0.0
	if from_salary > 0 and base:
		amount = round(flt(base) / (s.salary_days_divisor or 30) * from_salary, 2)

	dates = sorted(list(set(str(l.get("attendance_date") or "") for l in ls if l.get("attendance_date"))))
	periods_str = ", ".join(dates) if dates else str(period_end)

	return {
		"total": total,
		"from_leave": from_leave,
		"from_salary": from_salary,
		"base": flt(base or 0.0),
		"amount": amount,
		"periods_str": periods_str,
		"waived_days": waived_days,
		"waived_count": len(waived),
		"net_overtime_minutes": net_overtime_minutes,
		"deductible_count": len(deductible),
	}


def month_end_job(date=None):
	d = getdate(date or today())
	if d != get_last_day(d):
		return
	result = run_month_end_process(d, dry_run=False, triggered_by="Scheduler")
	# Generate/lock monthly attendance report after successful month-end deduction run.
	try:
		s = settings()
		if cint(getattr(s, "auto_generate_monthly_report", 1)):
			from attendance_policy.monthly_report import generate_monthly_attendance_report
			generate_monthly_attendance_report(month=d, company=s.company, force=0, generated_by="Scheduler (Month End)", lock=1)
	except Exception:
		frappe.log_error(title="Monthly attendance report auto-generation failed")
	return result


def run_month_end_process(period_end, dry_run=False, triggered_by="Manual"):
	"""Run month-end (dry or live) and create a run log."""
	s = settings()
	period_end = getdate(period_end)
	# Recompute pending logs so final OUT/overtime is reflected
	recompute_pending_logs_for_period(period_end, s=s)

	logs = frappe.get_all(
		"Late Arrival Log",
		filters={"status": "Pending", "attendance_date": ["<=", period_end]},
		fields=[
			"name", "employee", "employee_name", "attendance_date", "deduction_days",
			"attendance_status", "grade", "net_overtime_minutes", "late_minutes",
			"overtime_minutes", "overtime_offset_minutes",
		],
		order_by="attendance_date asc",
	)
	by = {}
	for l in logs:
		by.setdefault(l.employee, []).append(l)

	exempt_emps = get_exempt_employees(s)
	results = []
	for emp, ls in by.items():
		if emp in exempt_emps:
			# Mark exempt pending logs processed with no deduction
			if not dry_run:
				for l in ls:
					frappe.db.set_value("Late Arrival Log", l.name, {"status": "Processed", "deduction_entry": None})
				frappe.db.commit()
			continue
		calc = calculate_employee_deduction(emp, ls, period_end, s)
		emp_name = ls[0].employee_name or frappe.db.get_value("Employee", emp, "employee_name") or emp
		if dry_run:
			results.append({
				"employee": emp,
				"employee_name": emp_name,
				"late_days": calc["total"],
				"from_leave": calc["from_leave"],
				"from_salary": calc["from_salary"],
				"salary_amount": calc["amount"],
				"logs": len(ls),
				"waived_days": flt(sum(1 for x in ls if _is_waived_overtime_log(x)), 4),
				"waived_count": calc["waived_count"],
				"net_overtime_minutes": calc["net_overtime_minutes"],
				"dates_covered": calc["periods_str"],
				"status": "Dry Run",
			})
		else:
			try:
				entry_name = process_employee(emp, ls, period_end, s, calc=calc)
				frappe.db.commit()
				results.append({
					"employee": emp,
					"employee_name": emp_name,
					"status": "Success",
					"late_days": calc["total"],
					"from_leave": calc["from_leave"],
					"from_salary": calc["from_salary"],
					"salary_amount": calc["amount"],
					"entry": entry_name,
					"waived_count": calc["waived_count"],
					"net_overtime_minutes": calc["net_overtime_minutes"],
				})
			except Exception as e:
				frappe.db.rollback()
				frappe.log_error(title=f"Late deduction failed: {emp}")
				results.append({
					"employee": emp,
					"employee_name": emp_name,
					"status": "Failed",
					"error": str(e),
					"waived_count": calc["waived_count"],
					"net_overtime_minutes": calc["net_overtime_minutes"],
				})

	_create_month_end_run_log(period_end, dry_run, triggered_by, results)
	return {
		"period_end": str(period_end),
		"dry_run": bool(dry_run),
		"employees_processed": len(results),
		"details": results,
	}


def _create_month_end_run_log(period_end, dry_run, triggered_by, results):
	try:
		totals = {
			"employees_processed": len(results),
			"total_late_days": flt(sum(flt(r.get("late_days") or 0) for r in results), 4),
			"total_leave_days": flt(sum(flt(r.get("from_leave") or 0) for r in results), 4),
			"total_salary_days": flt(sum(flt(r.get("from_salary") or 0) for r in results), 4),
			"total_salary_amount": flt(sum(flt(r.get("salary_amount") or 0) for r in results), 2),
			"total_waived_days": flt(sum(flt(r.get("waived_days") or 0) for r in results), 4),
			"total_net_overtime_minutes": cint(sum(cint(r.get("net_overtime_minutes") or 0) for r in results)),
		}
		doc = frappe.get_doc({
			"doctype": "Month End Run Log",
			"period_end": getdate(period_end),
			"run_type": "Dry Run" if dry_run else "Live Run",
			"run_by": frappe.session.user,
			"run_on": now_datetime(),
			**totals,
			"employee_details": [
				{
					"employee": r.get("employee"),
					"employee_name": r.get("employee_name"),
					"late_days": flt(r.get("late_days") or 0),
					"from_leave": flt(r.get("from_leave") or 0),
					"from_salary": flt(r.get("from_salary") or 0),
					"salary_amount": flt(r.get("salary_amount") or 0),
					"waived_days": flt(r.get("waived_days") or 0),
					"net_overtime_minutes": cint(r.get("net_overtime_minutes") or 0),
					"result": r.get("status") or ("Dry Run" if dry_run else ""),
				}
				for r in results
			],
		})
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Failed to create Month End Run Log")


def process_employee(emp, ls, period_end, s, calc=None):
	"""Process one employee's pending logs for a period.

	- Deductible late logs create/update deduction entry (leave-first then salary).
	- Waived-by-overtime logs are marked Processed with no deduction.
	- Non-late pending logs are marked Processed.
	"""
	if calc is None:
		calc = calculate_employee_deduction(emp, ls, period_end, s)

	deductible = [l for l in ls if _is_deductible_late_log(l)]
	waived = [l for l in ls if _is_waived_overtime_log(l)]
	others = [l for l in ls if l not in deductible and l not in waived]

	total = calc["total"]
	from_leave = calc["from_leave"]
	from_salary = calc["from_salary"]
	company = frappe.db.get_value("Employee", emp, "company")
	entry_name = None

	if total > 0 and deductible:
		entry = frappe.get_doc({
			"doctype": "Late Deduction Entry",
			"employee": emp,
			"period_end": period_end,
			"late_days": total,
			"from_leave": from_leave,
			"from_salary": from_salary,
			"included_periods": calc["periods_str"],
		}).insert(ignore_permissions=True)

		if from_leave > 0:
			lle = frappe.get_doc({
				"doctype": "Leave Ledger Entry",
				"employee": emp,
				"company": company,
				"leave_type": s.casual_leave_type,
				"transaction_type": "Late Deduction Entry",
				"transaction_name": entry.name,
				"leaves": -from_leave,
				"from_date": period_end,
				"to_date": period_end,
				"is_carry_forward": 0,
				"is_expired": 0,
			})
			lle.insert(ignore_permissions=True)
			lle.submit()
			entry.leave_ledger_entry = lle.name

		if from_salary > 0:
			if not calc["base"]:
				frappe.throw(f"No Salary Structure Assignment for {emp}")
			amount = calc["amount"]
			existing_ads = frappe.get_all(
				"Additional Salary",
				filters={"employee": emp, "salary_component": s.salary_component, "payroll_date": period_end},
				pluck="name",
			)
			for ads_name in existing_ads:
				try:
					ads_doc = frappe.get_doc("Additional Salary", ads_name)
					if ads_doc.docstatus == 1:
						ads_doc.cancel()
					ads_doc.delete()
				except Exception:
					pass

			add = frappe.get_doc({
				"doctype": "Additional Salary",
				"employee": emp,
				"company": company,
				"salary_component": s.salary_component,
				"amount": amount,
				"payroll_date": period_end,
				"overwrite_salary_structure_amount": 1,
			})
			add.insert(ignore_permissions=True)
			add.submit()
			entry.additional_salary, entry.salary_amount = add.name, amount

			if s.create_journal_entry and s.je_debit_account and s.je_credit_account:
				je = frappe.get_doc({
					"doctype": "Journal Entry",
					"voucher_type": "Journal Entry",
					"company": company,
					"posting_date": period_end,
					"user_remark": f"Late arrival deduction {emp} {period_end}",
					"accounts": [
						{"account": s.je_debit_account, "debit_in_account_currency": amount},
						{"account": s.je_credit_account, "credit_in_account_currency": amount},
					],
				})
				je.insert(ignore_permissions=True)
				entry.journal_entry = je.name

		entry.save(ignore_permissions=True)
		entry_name = entry.name

	# Mark logs
	for l in deductible:
		frappe.db.set_value("Late Arrival Log", l.name, {"status": "Processed", "deduction_entry": entry_name})
	for l in waived:
		# Waived by overtime: no deduction entry
		frappe.db.set_value("Late Arrival Log", l.name, {"status": "Processed", "deduction_entry": None, "deduction_days": 0})
	for l in others:
		frappe.db.set_value("Late Arrival Log", l.name, {"status": "Processed", "deduction_entry": None})

	return entry_name

