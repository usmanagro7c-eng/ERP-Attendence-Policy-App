frappe.query_reports["Monthly Attendance Deduction Summary"] = {
	filters: [
		{ fieldname: "period_type", label: __("Period Type"), fieldtype: "Select", options: "Month\nYear", default: "Month", reqd: 1 },
		{ fieldname: "month", label: __("Month (any date in month)"), fieldtype: "Date", default: frappe.datetime.month_start(), reqd: 1, depends_on: "eval:doc.period_type=='Month'" },
		{ fieldname: "year", label: __("Year"), fieldtype: "Int", default: new Date().getFullYear(), reqd: 0, depends_on: "eval:doc.period_type=='Year'" },
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nOn Time\nLate\nCovered by Overtime\nAbsent\nOn Leave\nExempt" },
	],
	onload: function (report) {
		report.page.add_inner_button(__("Download Excel"), function () {
			const values = report.get_filter_values();
			frappe.call({
				method: "attendance_policy.attendance_policy.report.monthly_attendance_deduction_summary.monthly_attendance_deduction_summary.download_excel",
				args: { month: values.month, company: values.company, department: values.department, period_type: values.period_type, year: values.year },
				freeze: true,
				freeze_message: __("Generating Excel..."),
				callback: function (r) { if (r.message) window.open(r.message); },
			});
		});
		report.page.add_inner_button(__("Download PDF"), function () {
			const values = report.get_filter_values();
			frappe.call({
				method: "attendance_policy.attendance_policy.report.monthly_attendance_deduction_summary.monthly_attendance_deduction_summary.download_pdf",
				args: { month: values.month, company: values.company, department: values.department, period_type: values.period_type, year: values.year },
				freeze: true,
				freeze_message: __("Generating PDF..."),
				callback: function (r) { if (r.message) window.open(r.message); },
			});
		});
	},
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.is_total) return `<span style="font-weight:700;">${value || ""}</span>`;
		if (column.fieldname === "late_days_total" && data.late_days_total > 0) return `<span style="font-weight:700;color:#dc2626;">${data.late_days_total}</span>`;
		if (column.fieldname === "waived_by_overtime_days" && data.waived_by_overtime_days > 0) return `<span style="font-weight:700;color:#2563eb;">${data.waived_by_overtime_days}</span>`;
		if (column.fieldname === "net_overtime_hours" && data.net_overtime_hours > 0) return `<span style="font-weight:700;color:#0d9488;">${parseFloat(data.net_overtime_hours).toFixed(2)}</span>`;
		if (column.fieldname === "hours_status" && data.hours_status === "Complete") return `<span style="font-weight:700;color:#16a34a;">${value}</span>`;
		if (column.fieldname === "hours_status" && (data.hours_status === "Short" || data.hours_status === "Missing OUT")) return `<span style="font-weight:700;color:#dc2626;">${value}</span>`;
		if (column.fieldname === "shortfall_hours" && data.shortfall_hours && data.shortfall_hours.startsWith("-") === false && data.shortfall_hours !== "00:00") return `<span style="font-weight:700;color:#dc2626;">${value}</span>`;
		return value;
	},
};