"""halvaro.hr: HR library of the Halvaro Infra estate. Importing this package does no I/O."""
from . import apiframes, availability, certs, coverage, crosswalk, holiday, org, pay, payroll, staffing
from ._version import __version__
from .apiframes import load_hr_frames
from .availability import (allocation_hours, availability_hours, utilisation)
from .certs import (ExpiryReport, booked_renewals, cert_status_on, expiry_report, education_level, expiring, renewal_chains, skill_latest, valid_on)
from .controlled import (ControlledAudit, controlled_work_audit)
from .coverage import (cert_intervals, cover_candidates, coverage_gap, project_crew, project_requirements)
from .crosswalk import (AmbiguousUsername, Resolution, build_username_index, overlapping_usernames, resolve_assignments, resolve_username)
from .holiday import (accrual_expected, carry_over_position, carry_over_projection, handler_options, high_carry_over, holiday_balance, holiday_ledger, holiday_year_bounds, holiday_year_label,
                      lapse_position, lapse_positions, lapse_summary, leave_vs_ledger, planned_holiday_split, taking_deadline)
from .holiday_results import (AccrualRow, AccrualRows, CarryOverProjectionRow, CarryOverProjectionRows, CarryOverRow, CarryOverRows, ColumnSpec, DepartmentLapse, HandlerOption, HighCarryOverRow,
                              HighCarryOverRows, HolidayBalance, LapseFlagCount, LapsePosition, LapsePositions, LapseSummary, LeaveLedgerRow, LeaveLedgerRows, LedgerRow, LedgerRows,
                              PlannedHolidayRow, PlannedHolidaySplit)
from .org import (Executives, check_term_contiguity, data_now, executives_on, headcount_on, org_on, status_on, tenure_years, term_changes, terms_on)
from .pay import (adjusted_gap, band_position, intake_pay_difference, intake_compa_by_grade, education_explained_share, gap_table, pay_frame, raw_gap, suppress_small_cells, with_education)
from .payroll import (payroll_aggregate)
from .staffing import (allocation_load, experience_summary, handover_report, planned_vs_actual_hours, staffing_candidates)

__all__ = ["__version__", "load_hr_frames", "terms_on", "org_on", "headcount_on", "data_now", "Executives", "executives_on", "status_on", "tenure_years", "term_changes", "check_term_contiguity", "holiday_year_label", "holiday_year_bounds", "holiday_balance", "holiday_ledger", "carry_over_position", "carry_over_projection", "accrual_expected", "leave_vs_ledger", "high_carry_over", "taking_deadline", "planned_holiday_split", "lapse_position", "lapse_positions", "lapse_summary", "handler_options", "pay_frame", "band_position", "raw_gap", "adjusted_gap", "gap_table", "suppress_small_cells", "intake_compa_by_grade", "intake_pay_difference", "build_username_index", "resolve_username", "resolve_assignments", "overlapping_usernames", "AmbiguousUsername", "Resolution", "valid_on", "cert_status_on", "renewal_chains", "booked_renewals", "expiring", "expiry_report", "ExpiryReport", "education_level", "skill_latest", "with_education", "education_explained_share", "project_requirements", "project_crew", "coverage_gap", "cover_candidates", "cert_intervals", "allocation_load", "handover_report", "experience_summary", "staffing_candidates", "planned_vs_actual_hours", "availability_hours", "utilisation", "allocation_hours", "controlled_work_audit", "ControlledAudit", "payroll_aggregate", "HolidayBalance", "LedgerRow", "CarryOverRow", "CarryOverProjectionRow", "AccrualRow", "LeaveLedgerRow", "HighCarryOverRow", "ColumnSpec", "LedgerRows", "CarryOverRows", "CarryOverProjectionRows", "AccrualRows", "LeaveLedgerRows", "HighCarryOverRows", "PlannedHolidayRow", "PlannedHolidaySplit", "LapsePosition", "LapsePositions", "LapseFlagCount", "DepartmentLapse", "LapseSummary", "HandlerOption"]
