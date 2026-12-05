frappe.ui.form.on("Late Arrival Log", {
	refresh: function (frm) {
		render_summary_banner(frm);
		const covered = frm.doc.attendance_status === "Covered by Overtime";
		frm.toggle_display("grade", !covered);
		frm.toggle_display("deduction_days", !covered || flt(frm.doc.deduction_days) > 0);

		if (frm.doc.deduction_entry) {
			frm.add_custom_button(__("View Deduction Entry"), function () {
				frappe.set_route("Form", "Late Deduction Entry", frm.doc.deduction_entry);
			}, __("Actions"));
		}
	},
});

function render_summary_banner(frm) {
	const status = frm.doc.attendance_status || (frm.doc.grade ? "Late" : "On Time");
	const colors = {
		"Late": { bg: "#fff7ed", border: "#fed7aa", text: "#9a3412", badge: "#f97316" },
		"Covered by Overtime": { bg: "#eff6ff", border: "#bfdbfe", text: "#1e40af", badge: "#3b82f6" },
		"On Time": { bg: "#f0fdf4", border: "#bbf7d0", text: "#166534", badge: "#22c55e" },
		"Absent": { bg: "#fef2f2", border: "#fecaca", text: "#991b1b", badge: "#ef4444" },
		"On Leave": { bg: "#f8fafc", border: "#e2e8f0", text: "#475569", badge: "#64748b" },
		"Exempt": { bg: "#f8fafc", border: "#e2e8f0", text: "#475569", badge: "#64748b" },
	};
	const conf = colors[status] || colors["On Time"];
	const arr_str = frm.doc.arrival_time ? String(frm.doc.arrival_time).substring(0, 5) : "--:--";
	const exit_str = frm.doc.exit_time ? String(frm.doc.exit_time).substring(0, 5) : "--:--";
	const in_used = frm.doc.in_time_used ? String(frm.doc.in_time_used).substring(0, 5) : "--:--";
	const out_used = frm.doc.out_time_used ? String(frm.doc.out_time_used).substring(0, 5) : "--:--";
	const date_str = frm.doc.attendance_date ? frappe.datetime.str_to_user(frm.doc.attendance_date) : "";
	const proc_badge = frm.doc.status === "Processed"
		? '<span class="badge" style="background-color: #10b981; color: white; padding: 5px 12px; border-radius: 12px; font-weight: 600; font-size: 12px;">Processed</span>'
		: '<span class="badge" style="background-color: #f59e0b; color: white; padding: 5px 12px; border-radius: 12px; font-weight: 600; font-size: 12px;">Pending</span>';

	let banner = `
		<div style="background: ${conf.bg}; border: 1px solid ${conf.border}; border-radius: 8px; padding: 12px 16px; margin-bottom: 15px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;">
			<div style="display: flex; align-items: center; gap: 14px;">
				<span style="background: ${conf.badge}; color: white; padding: 6px 14px; border-radius: 14px; font-weight: 700; font-size: 13px;">
					${frappe.utils.escape_html(status)}
				</span>
				<div>
					<div style="font-weight: 600; font-size: 15px; color: ${conf.text};">
						${frappe.utils.escape_html(frm.doc.employee_name || frm.doc.employee || "")} &mdash; ${date_str}
					</div>
					<div style="font-size: 12px; color: #4b5563; margin-top: 2px;">
						In: <b>${in_used}</b> &bull; Arrival: <b>${arr_str}</b> &bull; Out: <b>${out_used}</b> &bull; Exit: <b>${exit_str}</b>
						&bull; Late: <b>${frm.doc.late_minutes || 0} min</b>
						&bull; OT: <b>${frm.doc.overtime_minutes || 0} min</b>
						&bull; Net OT: <b style="color:#2563eb;">${frm.doc.net_overtime_minutes || 0} min</b>
						&bull; Deduction: <b style="color: #dc2626;">-${parseFloat(frm.doc.deduction_days || 0).toFixed(4)} days</b>
					</div>
				</div>
			</div>
			<div>${proc_badge}</div>
		</div>
	`;
	frm.dashboard.clear_headline();
	frm.dashboard.set_headline(banner);
}
