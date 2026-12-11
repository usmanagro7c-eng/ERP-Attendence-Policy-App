# Attendance Policy

Complete Frappe custom app for ERPNext v16 + HRMS v16 that enforces company attendance and leave rules, automates late-arrival deductions, sends daily attendance emails, provides late-comer analytics, and posts month-end salary deductions.

---

## ðŸŽ¯ Features

### 1. Daily Late Arrival Grading (Minute Precision)
- **Minute precision (seconds ignored):** All check-in/out times are truncated to `HH:MM` before comparison.
- **On-time rule:** employee is on time if `arrival_minute <= in_time` (example: `09:00:59` with in_time `09:00` is on time; `09:01:00` is late by 1 minute).
- **Global defaults:** `arrival_cutoff` is the default IN time; `default_out_time` is the default OUT time.
- **Per-employee timings:** each employee can have their own `in_time`, `out_time`, `overtime_allowed`, and `overtime_until` in **Attendance Policy Settings > Employee Timings**. Employees without a row use global defaults and have no overtime.
- **Grade windows are relative to the employee's own in_time.** Durations are derived from global settings (`grade1_end-arrival_cutoff`, `grade2_end-arrival_cutoff`, `second_half_cutoff-arrival_cutoff`) and shifted to the employee's in_time.
- **Default (09:00 in_time) grades:** Grade 1 = 1-60 min late (`0.166667` day), Grade 2 = 61-120 min (`0.333333`), Grade 3 = 121 min to before full-day cutoff (`0.5`), Full day at/after full-day cutoff (`1.0`).
- **Check-in Logic**: Uses first `IN` check-in for arrival and last `OUT` check-in for exit.
- **Half-Day Leave Tolerance**: `skip_morning_late_if_half_day_leave` skips morning late grading if an approved first-half leave exists.
- **Employment Boundaries**: Ignores employees prior to Date of Joining or after Relieving Date.

### 1b. Overtime Offsets Late (Same Day)
- Overtime is counted only when `overtime_allowed` is enabled for the employee and a last OUT punch exists.
- `overtime_minutes = max(0, min(last_out_minute, overtime_until) - out_time)`; time after `overtime_until` is never counted.
- Overtime **reduces late minutes before grading**: `effective_late = max(0, late_minutes - overtime_minutes)`. Grade/deduction is calculated from `effective_late` (original `late_minutes` is still stored for audit).
- If **fully covered** (`effective_late == 0` and late > 0): no leave/salary deduction. Log is marked **Covered by Overtime**. `net_overtime_minutes = overtime_minutes - late_minutes`.
- If **partially covered** (`effective_late > 0`): status remains **Late** with the reduced grade/deduction; net overtime = 0.
- If not late: `net_overtime_minutes = overtime_minutes`.
- No OUT punch / overtime not allowed means overtime = 0 (full late deduction applies normally).
- **No overtime salary/payment is created** in this version; only net overtime minutes are recorded/reported (hook point left for future payment).
- Daily job (21:00) and month-end recompute pending logs with final OUT data. Set `overtime_until` no later than the daily job run time (or rerun/recompute) so overtime is captured.

### 2. Leave Policy Enforcements (Memo Section 4)
- **Casual / Sick Leave**:
  - Max consecutive days cap (default 3 days).
  - **Adjacent Holiday / Sunday Counting (Fix 1)**: If a Casual/Sick leave range is adjacent to a Sunday or gazetted holiday (before `from_date` or after `to_date`), and the employee leaves the `reason` field empty, the adjacent holiday days are counted as leave and deducted from the casual leave balance. If a justification/reason is provided, adjacent holidays are not deducted.
  - **Encashment Limit (Fix 2)**: Enforces a strict annual maximum encashment cap (default 10 days per calendar year / leave period).
- **Annual Leave**:
  - Minimum 12 months continuous service requirement.
  - Advance application required (only `HR Manager` can override retrospective applications).
  - Maximum 2 leave parts per calendar year.

### 3. Month-End Processing & Salary Deductions
- **Leave-First Splitting**: Deducts late days from available Casual Leave balance first (creating a `Leave Ledger Entry`). The remainder is converted into a monetary deduction via `Additional Salary` (type: Deduction).
- **Stale Pending Log Sweep**: Automatically catches and processes all pending logs where `date <= period_end`, ensuring logs from prior un-run months are never left behind.
- **Interactive UI**: "Month-End Dry Run" button in `Attendance Policy Settings` opens a modal table displaying per-employee deduction breakdowns before any records are committed.
- **Payroll Timing Warning**: Validates `Salary Slip` creation and warns HR with an orange indicator if unprocessed pending late logs exist in the salary slip date range.

### 4. Notifications & Analytics
- **Daily HTML Email Report**: Sent at 21:00 to configured recipients with check-in/out times, late grades, absent employees, and habitual late-comers.
- **Deduplicated In-App Notifications**: Alerts HR Managers with an in-app `Notification Log` summarizing late arrivals.
- **Script Reports**:
  - `Daily Attendance Summary`: Detailed daily attendance log.
  - `Habitual Late Comers`: Filtered by frequency threshold.
  - `Late Comers by Grade`: Multi-grade stacked bar chart and tabular breakdown by employee and department.
- **Dashboard & Workspace**: Dedicated `Attendance Policy` Workspace and Dashboard with real-time analytics.

---

## ðŸ›ï¸ Architectural Design Choices

### Adjacent Holiday Leave Counting (`Leave Ledger Entry`)
When a Casual Leave application with adjacent holidays is submitted without justification:
1. The app creates a supplementary negative `Leave Ledger Entry` linked to the submitted `Leave Application` (`transaction_type="Leave Application"`, `transaction_name=doc.name`).
2. **Why this approach?**
   - In Frappe HRMS, `Leave Ledger Entry` is the source of truth for all leave balance calculations (`get_leave_balance_on`).
   - Standard HRMS lifecycle automatically deletes linked ledger entries when a `Leave Application` is cancelled (`on_cancel`).
   - This guarantees 100% transactional integrity: no orphan ledger entries on cancel/amend, accurate leave reports, and complete compatibility with ERPNext payroll.

### Recommended Payroll Order of Operations
To ensure accurate salary slip generation:
1. **Daily**: Automated job runs at 21:00 to grade daily check-ins.
2. **Month-End (Last Day of Month)**: 
   - Open **Attendance Policy Settings** $\rightarrow$ click **Actions $\rightarrow$ Month-End Dry Run** to preview deductions.
   - Click **Actions $\rightarrow$ Run Month-End** (or let the automated scheduler run at 23:30).
3. **Salary Slip Generation**: 
   - Generate Salary Slips for the month.
   - ERPNext will automatically pull in the `Additional Salary` late deductions created by the month-end job.
   - If HR attempts to create a Salary Slip while pending late logs remain, an orange banner will warn them.

---

## ðŸš« Out of Scope

The following items are explicitly **out of scope** for this release:
- **Early Leaving Penalties**: The memo only penalizes late arrival. Early departures are recorded in the exit log but not penalized.
- **Lunch / Prayer Break Tracking**: Multiple daily check-ins for lunch/prayer breaks are not tracked or graded (standard biometrics only supply arrival and exit punches).

---

## âš™ï¸ Attendance Policy Settings Reference

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `company` | Link (Company) | - | Target company |
| `arrival_cutoff` | Time | `09:00:00` | On-time arrival threshold |
| `default_out_time` | Time | `18:00:00` | Default official leaving time (used when employee has no timing row) |
| `grade1_end` | Time | `10:00:00` | Grade 1 upper bound |
| `grade2_end` | Time | `11:00:00` | Grade 2 upper bound |
| `second_half_cutoff` | Time | `13:30:00` | Full day deduction threshold |
| `grade1_deduction` | Float | `0.166667` | Deduction fraction for Grade 1 (1/6 day) |
| `grade2_deduction` | Float | `0.333333` | Deduction fraction for Grade 2 (1/3 day) |
| `grade3_deduction` | Float | `0.500000` | Deduction fraction for Grade 3 (1/2 day) |
| `full_day_deduction` | Float | `1.000000` | Deduction fraction for Full Day (1 day) |
| `casual_leave_type` | Link (Leave Type) | - | Link to Casual / Sick Leave Type |
| `annual_leave_type` | Link (Leave Type) | - | Link to Annual Leave Type |
| `count_adjacent_holidays` | Check | `1` | Count adjacent Sundays/holidays if reason is empty |
| `adjacent_holidays_in_3day_cap`| Check | `0` | Include counted holidays inside the 3-day consecutive limit |
| `max_consecutive_casual` | Int | `3` | Maximum consecutive casual leave days |
| `max_encashable_days` | Int | `10` | Maximum casual leave encashment days allowed per year |
| `skip_morning_late_if_half_day_leave` | Check | `1` | Do not mark morning late if approved first-half leave exists |
| `include_skip_auto_attendance_checkins` | Check | `1` | Include check-ins with Skip Auto Attendance (Biometric/ZKTeco sync) |
| `warn_salary_slip_pending_late` | Check | `1` | Show warning indicator on Salary Slip if pending late logs exist |
| `enable_hr_notification` | Check | `1` | Send in-app notification to HR Managers |
| `habitual_threshold` | Int | `3` | Monthly late threshold for habitual classification |
| `report_recipients` | Small Text | - | Comma or newline-separated recipient emails |
| `deduct_from_leave_first` | Check | `1` | Deduct from leave balance before salary |
| `salary_component` | Link (Salary Component) | `Late Arrival Deduction` | Salary component for cash deductions |
| `salary_days_divisor` | Int | `30` | Per-day salary calculation divisor |
| `create_journal_entry` | Check | `0` | Optionally generate direct journal entries |
| `exempt_employees` | Table | - | List of employees exempted from late grading, deductions, and absence tracking |
| `employee_timings` | Table (Employee Attendance Timing) | - | Per-employee in_time/out_time/overtime_allowed/overtime_until. Rows are unique per employee. |

---

## ðŸš€ Installation & Setup

### 1. Install App
```bash
cd /path/to/frappe-bench
bench get-app https://github.com/usmanagro7c-eng/ERP-Attendence-Policy-App.git
bench --site <YOUR_SITE> install-app attendance_policy
bench --site <YOUR_SITE> migrate
```

### 2. Auto-Provision Default Setup
You can automatically provision company shifts, leave types, and holiday lists:
1. Open **Attendance Policy Settings**.
2. Click **Actions $\rightarrow$ Setup Default Shifts & Policy**.
3. Select your Company and click **Create Configuration**.

---

## ðŸ“Š Reports, Charts & Exports

### Script Reports (all support filters: Company, From Date/Date/Month, To Date, Department, Employee, Status; Excel/CSV export via Frappe)
- **Daily Attendance Summary**: in_time, arrival (HH:MM), late minutes, grade, OT, OT offset, net OT, status. Includes donut chart (On Time/Late/Covered by Overtime/Absent/On Leave).
- **Late Comers by Grade**: excludes days waived by overtime; shows â€œWaived by Overtime (days)â€ column; stacked grade chart.
- **Habitual Late Comers**: excludes waived-by-overtime days; shows waived count and net OT.
- **Overtime Summary** (new): per employee/day OT minutes, offset, net OT, net OT hours; totals per employee and department; top-15 net OT hours chart.
- **Monthly Attendance Deduction Summary** (new): one row per employee/month with working/present/absent/on-time/late-by-grade/waived/late minutes/leave deducted/salary deducted/net OT hours. Excel + PDF download.
- **Employee Timing Sheet** (new): current in/out/overtime settings for every employee (print/verify).

### Dashboards / Workspace
- Number cards: Late Today, On Time Today, Absent Today, Covered by Overtime Today, Late This Month, Habitual Late-Comers This Month, Net Overtime Hours This Month.
- Charts: Daily Late Trend (last 30 days), Grade Distribution (this month), Late Arrivals by Employee, Late Comers by Grade.

### Exports / Logs
- Settings Actions: **Download Monthly Report (Excel)** and **Download Monthly Report (PDF)** (month/year + optional company/department).
- Month-End Dry Run modal: shows waived-by-overtime count and **Download as Excel**.
- Audit logs: **Attendance Timing Change Log** (employee timing changes) and **Month-End Run Log** (dry/live run totals + per-employee summary).

<!-- TODO: add screenshots -->
- ![Daily Attendance Summary](docs/screenshots/daily-attendance-summary.png)
- ![Overtime Summary](docs/screenshots/overtime-summary.png)
- ![Month-End Dry Run](docs/screenshots/month-end-dry-run.png)

## ðŸ§ª Automated Testing

Run the full Frappe automated integration test suite:
```bash
bench --site <YOUR_SITE> run-tests --app attendance_policy
```

Expected result:
```
Ran 14 tests in ~7s
OK
Ran 5 tests in ~0.001s
OK
```

---

## ðŸ“„ License
MIT License.

## 9. Monthly Attendance Report (Automatic + Evidence)

- A scheduled job runs on the last day of each month at 23:45 (after month-end deductions) and generates a **Monthly Attendance Report** (one per company per month).
- Manual generation is available from **Attendance Policy Settings â†’ Generate Monthly Report** for any past month.
- Idempotent: regenerating the same unlocked month updates the same record. If a month is locked (after month-end submission), regeneration creates a new version and keeps the previous report linked.
- Output:
  - Excel (attached): `Summary`, `Leave Detail`, `Late & Deduction Proof`, `Overtime Proof`, `Raw Check-ins`, `Rules Used`, `Verification`.
  - PDF (attached): company summary + one evidence section per employee.
  - Email to `Reports & Email` recipients with both files attached.
  - In-app notification to HR Managers with link to the report.
- Verification: totals are cross-checked against detail rows. Any mismatch is shown as a red warning in the report and email.
- Leave days in the report exclude Sundays and official holidays (employee holiday list, fallback company holiday list). Approved leaves only; half-day = 0.5; cross-month leaves count only days inside the selected month. Adjacent Sunday/holiday leave days counted by policy are shown separately.

## 10. UI Layout (Simplified)

- **Attendance Policy Settings** is organized into tabs: General, Employee Timings, Late Rules, Leave Rules, Month-End & Salary, Reports & Email, Exemptions.
- **General** holds company and office IN/OUT times. **Late Rules** holds deduction start/cutoffs and grade fractions (separate from office timing).
- Main actions are available as buttons: Dry Run Month-End, Run Month-End, Generate Monthly Report.
- Workspace includes shortcuts to Monthly Attendance Reports and key reports.

## 11. Testing

