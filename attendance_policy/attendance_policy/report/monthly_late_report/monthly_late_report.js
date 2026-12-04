frappe.query_reports["Monthly Late Report"] = {
	filters: [
		{
			fieldname: "month",
			label: __("Month"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "department",
			label: __("Department"),
			fieldtype: "Link",
			options: "Department",
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "only_habitual",
			label: __("Only Habitual Late-Comers"),
			fieldtype: "Check",
		},
		{
			fieldname: "include_exempt",
			label: __("Include Exempt Employees"),
			fieldtype: "Check",
		},
	],
	onload: function (report) {
		report.page.add_inner_button(__("Download Excel"), function () {
			const values = report.get_filter_values();
			frappe.call({
				method:
					"attendance_policy.attendance_policy.report.monthly_late_report.monthly_late_report.download_excel",
				args: values,
				freeze: true,
				freeze_message: __("Generating Excel file..."),
				callback: function (r) {
					if (r.message) {
						window.open(r.message);
					}
				},
			});
		});
	},
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		if (column.fieldname === "total" && data.total > 0) {
			return `<span style="font-weight: 700; color: #b91c1c;">${data.total}</span>`;
		}
		if (column.fieldname === "habitual") {
			if (data.habitual === "Yes") {
				return `<span class="indicator-pill red" style="font-weight: 700;">Habitual</span>`;
			}
			return `<span class="indicator-pill green">No</span>`;
		}
		if (column.fieldname === "is_exempt") {
			if (data.is_exempt === "Yes") {
				return `<span class="indicator-pill orange">Exempt</span>`;
			}
			return "";
		}
		if (column.fieldname === "g1" && data.g1 > 0) {
			return `<span style="color: #b45309; font-weight: 600;">${data.g1}</span>`;
		}
		if (column.fieldname === "g2" && data.g2 > 0) {
			return `<span style="color: #c2410c; font-weight: 600;">${data.g2}</span>`;
		}
		if (column.fieldname === "g3" && data.g3 > 0) {
			return `<span style="color: #b91c1c; font-weight: 700;">${data.g3}</span>`;
		}
		if (column.fieldname === "days" && data.days > 0) {
			return `<span style="font-weight: 700; color: #dc2626;">${parseFloat(data.days).toFixed(2)}d</span>`;
		}
		if (column.fieldname === "off_days" && data.off_days > 0) {
			return `<span style="font-weight: 700; color: #b45309;">${data.off_days}</span>`;
		}
		return value;
	},
};
