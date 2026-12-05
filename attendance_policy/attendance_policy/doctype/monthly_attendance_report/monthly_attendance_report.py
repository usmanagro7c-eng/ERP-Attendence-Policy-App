import frappe
from frappe.model.document import Document
from frappe import _
from frappe.utils import getdate, now_datetime


class MonthlyAttendanceReport(Document):
    def validate(self):
        if self.month_start and self.month_end:
            if getdate(self.month_start) > getdate(self.month_end):
                frappe.throw(_("Month Start must be before Month End"))
