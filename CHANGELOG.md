# Changelog

All notable changes to the `attendance_policy` Frappe custom app will be documented in this file.


## 0.0.5 - Monthly Evidence Report + UI Cleanup

- Overtime now reduces late minutes before grading (`effective_late = late_minutes - overtime_minutes`): partial overtime lowers grade/deduction; full cover still marks `Covered by Overtime` with 0 deduction.
- Added `Monthly Attendance Report` DocType (one per company/month) with frozen JSON snapshot, Excel/PDF attachments, verification status, and versioning/lock support.
- Added automatic month-end monthly report generation (scheduler 23:45 on last day, after deductions) and manual "Generate Monthly Report" action.
- Report evidence includes Summary, Leave Detail, Late & Deduction Proof, Overtime Proof, Raw Check-ins, and Rules Used sheets; PDF includes company summary and per-employee evidence sections.
- Leave day calculation excludes Sundays/official holidays, supports half-day (0.5), and counts cross-month leaves only inside the month; adjacent holiday leave counted by policy shown separately.
- Verification block compares summary totals to detail rows and surfaces mismatches as warnings.
- Email to report recipients and in-app notification to HR Managers on report generation.
- Settings UI reorganized into tabs (General, Employee Timings, Late Rules, Leave Rules, Month-End & Salary, Reports & Email, Exemptions) with clearer labels; office IN/OUT separated from late deduction rules.
- Added tests for monthly report generation, idempotency, lock/versioning, leave-day rules, evidence totals, Excel sheets, PDF, no-data month, and mismatch warning.

## [v0.0.4] - 2026-12-04

### Added
- **Per-employee timings:** New `Attendance Policy Employee Timing` child table on `Attendance Policy Settings` (`employee`, `in_time`, `out_time`, `overtime_allowed`, `overtime_until`) with validation and a bulk add/update dialog (department/designation filters).
- **Global default out time:** Added `default_out_time` (default `18:00:00`). Employees without a timing row use global defaults and have no overtime.
- **Minute-precision late calculation:** Check-in/out times are truncated to minutes before comparison. `09:00:59` at 09:00 in_time is on time; `09:01:00` is 1 minute late.
- **Relative grading:** Grade windows are derived from global durations and shifted relative to each employee's own `in_time`.
- **Overtime offset (same day):** Overtime minutes (`min(out, overtime_until) - out_time`) can waive late deductions when OT >= late minutes. Waived logs are marked `Covered by Overtime` with net overtime recorded; no overtime payment is created.
- **Daily log audit fields:** `Late Arrival Log` extended with `in_time_used`, `out_time_used`, `late_minutes`, `overtime_minutes`, `overtime_offset_minutes`, `net_overtime_minutes`, and `attendance_status`.
- **Audit logs:** `Attendance Timing Change Log` (read-only) and `Month-End Run Log` (dry/live run totals + per-employee summary).
- **New reports:** `Overtime Summary`, `Monthly Attendance Deduction Summary` (Excel/PDF download), `Employee Timing Sheet`.
- **Exports:** Settings actions for monthly Excel/PDF download; Month-End Dry Run â€œDownload as Excelâ€.
- **Dashboard cards/charts:** On Time Today, Absent Today, Covered by Overtime Today, Net Overtime Hours This Month, Grade Distribution This Month.

### Changed
- Daily grading, realtime grading, and month-end recompute pending logs with final OUT/overtime data.
- Month-end skips logs waived by overtime and records them as waived in dry run/run log.
- Daily Attendance Summary, Late Comers by Grade, Habitual Late Comers extended with HH:MM/overtime/waived columns and filters.
- Existing unit/integration tests updated for minute-precision boundary; new tests added for overtime/timing/audit/export cases.

## [v0.0.3] - 2026-10-30

### Added
- **Employee Policy Exemption Table:** Added Child DocType `Attendance Policy Exempt Employee` and `exempt_employees` table on `Attendance Policy Settings`. Exempted employees (e.g. Executives, Directors) are completely bypassed from late arrival grading, deduction entries, absence tracking, and leave penalties.
- **Biometric Check-in Ingestion:** Added `include_skip_auto_attendance_checkins` in `Attendance Policy Settings` (default `1` / ON) to process `Employee Checkin` records created by biometric synchronization tools (such as `zkteco_sync`) that mark punches with `skip_auto_attendance=1`.
- **Company-Scoped Daily Processing:** Scoped absent detection and checkin evaluation to `s.company` when configured, aligning processing with the target company (e.g. `Usman`).
- **Integration Test:** Added `test_daily_job_with_skip_auto_attendance_biometric` and `test_exempt_employee_bypass` verifying biometric check-in ingestion and exemption table behavior.

---

## [v0.0.2] - 2026-10-29

### Added
- **Settings Validation:** Mandatory constraints on deduction fractions (0..1), ascending cutoffs, positive divisor, valid non-party Journal Entry accounts, and recipient emails.
- **Adjacent Holiday Leave Counting:** Added `count_adjacent_holidays` setting to count Sunday/holiday chains as leaves when Leave Application Reason is empty (creates and reconciles extra Leave Ledger Entries).
- **Casual Leave Encashment Cap:** Validates that total casual leave encashed does not exceed `max_encashable_days` (default 10) in a calendar year.
- **In-App HR Notifications:** Generates deduplicated `Notification Log` for HR Managers at the end of the daily job.
- **"Late Comers by Grade" Report & Stacked Chart:** New Script Report with stacked bar chart, Dashboard Chart, and Workspace Number Cards ("Late Today", "Late This Month", "Habitual Late-Comers").
- **Settings Month-End UI Actions:** Added "Month-End Dry Run" (preview modal) and "Run Month-End" buttons in `Attendance Policy Settings`.
- **Default Configuration Automation:** Added whitelisted method and Settings button "Create Default Configuration" to idempotently provision Shifts, Leave Types, and Holiday Lists.
- **Salary Slip Unprocessed Late Warning:** Displays warning on Salary Slip creation/validation if pending late logs exist in the slip's period.
- **Comprehensive Frappe Unit Tests:** Integrated `FrappeTestCase` automated test suite runnable via `bench run-tests`.

### Fixed
- **Stale Pending Logs:** Month-end processing now picks up all unhandled Pending logs (`attendance_date <= period_end`).
- **Check-in Direction & Timing Robustness:** Handles `IN`/`OUT` and `skip_auto_attendance`; skips pre-hire and post-relieving employees; supports morning half-day leave skipping.
- **Check-in Modification Sync:** Updates exit/arrival on existing Pending Late Arrival Logs when check-ins are modified or added retroactively.

---

## [v0.0.1] - 2026-10-28

### Added
- Core late arrival grading across 4 slabs (Grade 1: 1/6 day, Grade 2: 1/3 day, Grade 3: 1/2 day, Second Half: 1.0 day).
- Scheduled daily attendance job (`daily_job`) with HTML email summary.
- Scheduled month-end job (`month_end_job`) with casual leave absorption and Additional Salary posting.
- Basic leave validations (max 3 consecutive casual days, 12-month annual leave service requirement, prior approval, max 2 parts per year).
- Habitual Late Comers Report and Late Arrivals Dashboard.
