frappe.query_reports["Daily Attendance Summary"] = {
	filters: [
		{
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "department",
			label: __("Department"),
			fieldtype: "Link",
			options: "Department",
		},
		{
			fieldname: "employee",
			label: __("Employee"),
			fieldtype: "Link",
			options: "Employee",
		},
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			options: "\nOn Time\nLate\nCovered by Overtime\nAbsent\nOn Leave\nExempt",
		},
		{
			fieldname: "late_reason",
			label: __("Late Reason"),
			fieldtype: "Data",
		},
	],
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		if (column.fieldname === "status") {
			const colors = {
				"On Time": "green",
				"Late": "orange",
				"Covered by Overtime": "blue",
				"Absent": "red",
				"On Leave": "grey",
				"Exempt": "darkgrey",
			};
			const color = colors[data.status] || "grey";
			return `<span class="indicator-pill ${color}" style="font-weight: 600;">${frappe.utils.escape_html(data.status || "")}</span>`;
		}

		if (column.fieldname === "late_grade" && data.late_grade) {
			let color_map = {
				"Grade 1": "background-color: #fef3c7; color: #92400e; border: 1px solid #fde68a;",
				"Grade 2": "background-color: #ffedd5; color: #9a3412; border: 1px solid #fed7aa;",
				"Grade 3": "background-color: #fee2e2; color: #991b1b; border: 1px solid #fecaca;",
			};
			let style = color_map[data.late_grade] || "background-color: #f3f4f6; color: #374151;";
			return `<span style="padding: 2px 10px; border-radius: 12px; font-size: 11px; font-weight: 700; ${style}">${data.late_grade}</span>`;
		}

		if (column.fieldname === "late_minutes" && data.late_minutes > 0) {
			return `<span style="font-weight: 700; color: #dc2626;">${data.late_minutes}</span>`;
		}
		if (column.fieldname === "net_overtime_minutes" && data.net_overtime_minutes > 0) {
			return `<span style="font-weight: 700; color: #2563eb;">${data.net_overtime_minutes}</span>`;
		}
		return value;
	},
};
