frappe.query_reports["Employee Timing Sheet"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nOn Time\nLate\nCovered by Overtime\nAbsent\nOn Leave\nExempt" },
	],
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (column.fieldname === "overtime_allowed") {
			if (data.overtime_allowed === "Yes") return `<span class="indicator-pill blue">${__("Yes")}</span>`;
			return `<span class="indicator-pill grey">${__("No")}</span>`;
		}
		if (column.fieldname === "source") {
			if (data.source === "Employee Timing") return `<span style="color:#2563eb;font-weight:600;">${__("Employee Timing")}</span>`;
			return `<span class="text-muted">${__("Global Default")}</span>`;
		}
		return value;
	},
};
