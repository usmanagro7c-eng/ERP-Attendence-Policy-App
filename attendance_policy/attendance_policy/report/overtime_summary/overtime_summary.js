frappe.query_reports["Overtime Summary"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start(), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nOn Time\nLate\nCovered by Overtime\nAbsent\nOn Leave\nExempt" },
	],
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.is_total) {
			return `<span style="font-weight:700;">${value || ""}</span>`;
		}
		if (column.fieldname === "net_overtime_minutes" && data.net_overtime_minutes > 0) {
			return `<span style="font-weight:700;color:#2563eb;">${data.net_overtime_minutes}</span>`;
		}
		if (column.fieldname === "overtime_offset_minutes" && data.overtime_offset_minutes > 0) {
			return `<span style="font-weight:700;color:#0d9488;">${data.overtime_offset_minutes}</span>`;
		}
		return value;
	},
};
