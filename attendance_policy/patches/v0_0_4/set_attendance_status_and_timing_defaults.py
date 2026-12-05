import frappe


def execute():
	"""Backfill attendance_status for existing Late Arrival Log rows."""
	if not frappe.db.table_exists("Late Arrival Log"):
		return

	# Column may not exist yet if patch runs before schema sync; skip safely.
	if frappe.db.has_column("Late Arrival Log", "attendance_status"):
		# Late logs (have grade) default to Late
		frappe.db.sql(
			"""
			update `tabLate Arrival Log`
			set attendance_status = 'Late'
			where (attendance_status is null or attendance_status = '')
			  and coalesce(grade, '') in ('Grade 1','Grade 2','Grade 3')
			"""
		)

		# Remaining rows default to On Time
		frappe.db.sql(
			"""
			update `tabLate Arrival Log`
			set attendance_status = 'On Time'
			where (attendance_status is null or attendance_status = '')
			"""
		)

	# Ensure default_out_time is set
	if frappe.db.table_exists("Singles"):
		exists = frappe.db.sql(
			"""
			select value from `tabSingles`
			where doctype = %s and field = %s
			limit 1
			""",
			("Attendance Policy Settings", "default_out_time"),
		)
		if not exists or not (exists[0][0] or "").strip():
			# upsert: delete any empty row then insert
			frappe.db.sql(
				"""
				delete from `tabSingles`
				where doctype = %s and field = %s
				""",
				("Attendance Policy Settings", "default_out_time"),
			)
			frappe.db.sql(
				"""
				insert into `tabSingles` (doctype, field, value)
				values (%s, %s, %s)
				""",
				("Attendance Policy Settings", "default_out_time", "18:00:00"),
			)
