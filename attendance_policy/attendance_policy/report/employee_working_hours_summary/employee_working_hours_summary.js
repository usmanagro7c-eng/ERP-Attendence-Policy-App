frappe.query_reports["Employee Working Hours Summary"] = {
	filters: [
		{ fieldname: "period_type", label: __("Period Type"), fieldtype: "Select", options: "Day\nMonth\nYear", default: "Month", reqd: 1 },
		{ fieldname: "date", label: __("Date"), fieldtype: "Date", default: frappe.datetime.get_today(), depends_on: "eval:doc.period_type=='Day'" },
		{ fieldname: "month", label: __("Month (any date in month)"), fieldtype: "Date", default: frappe.datetime.month_start(), depends_on: "eval:doc.period_type=='Month'" },
		{ fieldname: "year", label: __("Year"), fieldtype: "Int", default: new Date().getFullYear(), depends_on: "eval:doc.period_type=='Year'" },
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
	],
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.is_total) return `<span style="font-weight:700;">${value || ""}</span>`;
		if (column.fieldname === "hours_status" && data.hours_status === "Complete") return `<span style="font-weight:700;color:#16a34a;">${value}</span>`;
		if (column.fieldname === "hours_status" && (data.hours_status === "Short" || data.hours_status === "Missing OUT")) return `<span style="font-weight:700;color:#dc2626;">${value}</span>`;
		if (column.fieldname === "shortfall_hours" && data.shortfall_hours && !String(data.shortfall_hours).startsWith("-") && data.shortfall_hours !== "00:00") return `<span style="font-weight:700;color:#dc2626;">${value}</span>`;
		return value;
	},
};