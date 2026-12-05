frappe.listview_settings["Late Arrival Log"] = {
	add_fields: ["grade", "status", "attendance_status", "deduction_days", "arrival_time", "employee_name", "attendance_date", "net_overtime_minutes"],
	get_indicator: function (doc) {
		const s = doc.attendance_status || (doc.grade ? "Late" : "On Time");
		if (s === "Covered by Overtime") return [__("Covered by Overtime"), "blue", "attendance_status,=,Covered by Overtime"];
		if (s === "On Time") return [__("On Time"), "green", "attendance_status,=,On Time"];
		if (s === "Absent") return [__("Absent"), "red", "attendance_status,=,Absent"];
		if (s === "On Leave") return [__("On Leave"), "gray", "attendance_status,=,On Leave"];
		if (s === "Exempt") return [__("Exempt"), "gray", "attendance_status,=,Exempt"];
		if (s === "Late") {
			if (doc.status === "Processed") return [__("Late (Processed)"), "green", "status,=,Processed"];
			if (doc.grade === "Grade 3") return [__("Grade 3 Late"), "red", "grade,=,Grade 3|status,=,Pending"];
			if (doc.grade === "Grade 2") return [__("Grade 2 Late"), "orange", "grade,=,Grade 2|status,=,Pending"];
			return [__("Grade 1 Late"), "orange", "grade,=,Grade 1|status,=,Pending"];
		}
		return [__(s), "gray", ""];
	},
	formatters: {
		grade: function (val, df, doc) {
			if (!val) return "";
			if (doc && doc.attendance_status === "Covered by Overtime") {
				return `<span class="text-muted" style="font-size:11px;">Waived by OT</span>`;
			}
			let color_map = {
				"Grade 1": "color: #b45309; background-color: #fef3c7; border: 1px solid #fde68a;",
				"Grade 2": "color: #c2410c; background-color: #ffedd5; border: 1px solid #fed7aa;",
				"Grade 3": "color: #b91c1c; background-color: #fee2e2; border: 1px solid #fecaca;",
			};
			let style = color_map[val] || "color: #374151; background-color: #f3f4f6;";
			return `<span style="padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; display: inline-block; ${style}">${frappe.utils.escape_html(val)}</span>`;
		},
		attendance_status: function (val) {
			const colors = {
				"On Time": "green",
				"Late": "orange",
				"Covered by Overtime": "blue",
				"Absent": "red",
				"On Leave": "grey",
				"Exempt": "darkgrey",
			};
			const color = colors[val] || "grey";
			return `<span class="indicator-pill ${color}" style="font-weight: 600;">${frappe.utils.escape_html(val || "")}</span>`;
		},
		deduction_days: function (val) {
			if (val === undefined || val === null || val === "" || parseFloat(val) === 0) return `<span class="text-muted">0.00d</span>`;
			return `<span style="font-weight: 600; color: #dc2626;">-${parseFloat(val).toFixed(2)}d</span>`;
		},
		status: function (val) {
			if (val === "Processed") {
				return `<span class="indicator-pill green" style="font-weight: 600;">${__("Processed")}</span>`;
			}
			return `<span class="indicator-pill orange" style="font-weight: 600;">${__("Pending")}</span>`;
		},
	},
};

