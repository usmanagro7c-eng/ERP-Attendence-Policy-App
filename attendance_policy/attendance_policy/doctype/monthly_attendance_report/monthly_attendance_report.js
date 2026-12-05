frappe.ui.form.on("Monthly Attendance Report", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.status !== "Locked") {
			frm.add_custom_button(__("Regenerate"), () => {
				frappe.confirm(__("Regenerate this report? This updates the same record (or creates a new version if locked)."), () => {
					frappe.call({
						method: "attendance_policy.monthly_report.generate_monthly_attendance_report",
						args: { month: frm.doc.month_start, company: frm.doc.company, force: 1 },
						freeze: true,
						freeze_message: __("Generating report..."),
						callback(r) {
							if (r.message) {
								frappe.show_alert({message: __("Report generated: {0}", [r.message.name]), indicator: "green"});
								frappe.set_route("Form", "Monthly Attendance Report", r.message.name);
							}
						}
					});
				});
			});
			frm.add_custom_button(__("Lock"), () => {
				frappe.call({
					method: "attendance_policy.monthly_report.lock_monthly_attendance_report",
					args: { name: frm.doc.name },
					freeze: true,
					callback() { frm.reload_doc(); }
				});
			});
		}
		if (frm.doc.verification_status === "Mismatch") {
			frm.dashboard.set_headline(`<div class="indicator-pill red">Verification Mismatch: ${frappe.utils.escape_html(frm.doc.verification_message || "")}</div>`);
		} else if (frm.doc.verification_status === "Matched") {
			frm.dashboard.set_headline(`<div class="indicator-pill green">Verification matched: totals equal detail evidence.</div>`);
		}
	}
});
