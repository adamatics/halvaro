"""Holiday ledger and carry-over. Legal values come from core facts and carry their status; policy values are keyword parameters."""
from __future__ import annotations

import calendar
import datetime as dt
import re
import warnings
from collections.abc import Iterable, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any, cast

import pandas as pd
from halvaro.core import FrameError, combine_status, fact
from halvaro.core.registry import function

from .holiday_results import (
    AccrualRows,
    CarryOverProjectionRows,
    CarryOverRows,
    DepartmentLapse,
    HandlerOption,
    HighCarryOverRows,
    HolidayBalance,
    LapseFlagCount,
    LapsePosition,
    LapsePositions,
    LapseSummary,
    LeaveLedgerRows,
    LedgerRows,
    PlannedHolidayRow,
    PlannedHolidaySplit,
)
from .org import PolicyDefault, _unique_key, policy_number

_ACCR = "legal.{c}.holiday.accrual_days_per_month"
_CAP = "legal.{c}.holiday.carryover.default_max_days"
_AGR = "legal.DK.holiday.carryover.agreement_max_days"
_START_M, _START_D = "legal.{c}.holiday.holiday_year_start.month", "legal.{c}.holiday.holiday_year_start.day"
_FORMAT = "legal.{c}.holiday.label_format"
_ANNUAL = "legal.{c}.holiday.annual_days"
_DEADLINE_M, _DEADLINE_D = "legal.DE.holiday.carryover.deadline_month_day.month", "legal.DE.holiday.carryover.deadline_month_day.day"
_ENT = ("hr.holiday_entitlement.emp_key", "hr.holiday_entitlement.holiday_year", "hr.holiday_entitlement.carried_in_days",
        "hr.holiday_entitlement.carry_over_agreement", "hr.holiday_entitlement.opening_balance")
_ACC = ("hr.holiday_accrual.emp_key", "hr.holiday_accrual.holiday_year", "hr.holiday_accrual.period", "hr.holiday_accrual.accrued_days",
        "hr.holiday_accrual.taken_days")
_LABELS = tuple(_FORMAT.format(c=c) for c in ("DK", "DE"))
_START_FACTS = tuple(_START_M.format(c=c) for c in ("DK", "DE")) + tuple(_START_D.format(c=c) for c in ("DK", "DE"))
_CAPS = (_CAP.format(c="DK"), _CAP.format(c="DE"), _AGR)
_WINDOW = "world.window_start"



def _numeric(frame: pd.DataFrame, columns: Sequence[str], what: str) -> pd.DataFrame:
    """A copy of the frame whose columns are numbers: an empty frame from a loader has object columns and a column of texts such as "2.08" is read as the number; a text that is no number is a FrameError naming the column."""
    out = frame.copy()
    for c in columns:
        try:
            out[c] = pd.to_numeric(out[c])
        except (ValueError, TypeError) as e:
            raise FrameError(f"{what} column {c} must hold numbers, it holds {out[c].map(type).value_counts().to_dict()} ({str(e)[:60]})") from e
    return out


def _need(frame: pd.DataFrame, columns: Sequence[str], what: str) -> None:
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise FrameError(f"{what} frame lacks column(s) {', '.join(missing)}")


def _country_of_label(label: str) -> str:
    """The country whose label_format fact (DK {y}/{y2}, DE {y}) matches the label; any other text raises FrameError."""
    for c in ("DK", "DE"):
        rx = str(fact(_FORMAT.format(c=c)).value).replace("{y}", r"\d{4}").replace("{y2}", r"\d{2}")
        if re.fullmatch(rx, str(label)):
            return c
    raise FrameError(f"holiday year {label!r} matches no label format (DK 2026/27, DE 2026)")


def _legal_status(*ids: str) -> str:
    return combine_status(fact(i).status for i in ids)


@function(facts=("legal.DK.holiday.holiday_year_start.month", "legal.DE.holiday.holiday_year_start.month", "legal.DK.holiday.label_format",
                 "legal.DE.holiday.label_format"), oracle="py:halvaro_gen/world/holiday.py::label_for")
def holiday_year_label(country: str, as_of: dt.date) -> str:
    """Use this when you need the label of the holiday year that contains a date, for DK or DE.

    The start month of the holiday year and the label format of the country are read from the legal facts at call time, so a changed fact changes the label. A date before the start month
    belongs to the holiday year that began in the previous calendar year.

    Rule: the label is the start year of the holiday year written in the label_format fact of the country (DK start year, slash, last two digits of the end year; DE the year).

    Args:
        country: "DK" or "DE".
        as_of: Any date.

    Returns:
        The label as text, for example "2026/27" (DK) or "2026" (DE).

    Raises:
        FrameError: country is not "DK" or "DE".

    Example:
        >>> import datetime as dt
        >>> from halvaro.hr import holiday_year_bounds, holiday_year_label
        >>> first_day, last_day = holiday_year_bounds("2026/27")
        >>> holiday_year_label("DK", first_day), holiday_year_label("DK", last_day)
        ('2026/27', '2026/27')
        >>> holiday_year_label("DK", first_day - dt.timedelta(days=1))
        '2025/26'
    """
    if country not in ("DK", "DE"):
        raise FrameError(f"country {country!r} is not DK or DE")
    month = fact(_START_M.format(c=country)).value
    y = as_of.year if as_of.month >= month else as_of.year - 1
    return str(fact(_FORMAT.format(c=country)).value.format(y=y, y2=f"{(y + 1) % 100:02d}"))


@function(facts=_START_FACTS + _LABELS, oracle="py:halvaro_gen/world/leave.py::hy_bounds")
def holiday_year_bounds(label: str) -> tuple[dt.date, dt.date]:
    """Use this when you have the label of a holiday year and need its first and last day.

    The country is read from the label format (DK "2026/27", DE "2026"). The first day is the start month and day of the holiday year of that country (legal facts) in the start year of the
    label. The last day is the day before the next holiday year starts.

    Args:
        label: Holiday year label, for example "2026/27" or "2026".

    Returns:
        (first_day, last_day) as dates, both inclusive.

    Raises:
        FrameError: the label matches no label format.

    Example:
        >>> from halvaro.hr import holiday_year_bounds
        >>> first_day, last_day = holiday_year_bounds("2026/27")
        >>> first_day.year, last_day.year
        (2026, 2027)
        >>> (last_day - first_day).days >= 364
        True
    """
    c = _country_of_label(label)
    start = dt.date(int(str(label)[:4]), fact(_START_M.format(c=c)).value, fact(_START_D.format(c=c)).value)
    end = dt.date(start.year + 1, start.month, start.day) - dt.timedelta(days=1)
    return start, end


@function(sources=_ENT + _ACC + ("hr.holiday_entitlement.entitlement_days",), facts=(_ANNUAL.format(c="DK"), _ANNUAL.format(c="DE"), _ACCR.format(c="DK"), _ACCR.format(c="DE")) + _LABELS,
          oracle="py:halvaro_gen/world/holiday.py::holiday_balance")
def holiday_balance(ent: pd.DataFrame, acc: pd.DataFrame, emp_key: str, holiday_year: str, as_of: dt.date) -> HolidayBalance:
    """Use this when you need the holiday balance of one person in one holiday year at the end of a month.

    Rule: balance_days = carried_in_days + accrued_days_ytd - taken_days_ytd. The sums run over the ledger periods of the person and holiday year up to the month of as_of, and as_of is
    read as the end of its month. entitlement_days is the full-year entitlement: it is reported and never used as accrued. A person with no entitlement row and no accrual rows gets a zero
    record (has_entitlement_row is False). legal_status is the combined status of the legal facts behind the country of the label.

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, entitlement_days, carried_in_days, carry_over_agreement.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.
        emp_key: Key of the person (EMP-).
        holiday_year: Holiday year label, for example "2026/27".
        as_of: A date. Its month is the last month counted.

    Returns:
        HolidayBalance, a frozen model whose fields carry a description and a unit (HolidayBalance.columns()): emp_key, holiday_year, as_of (ISO text), entitlement_days, carried_in_days,
        carry_over_agreement, accrued_days_ytd, taken_days_ytd, balance_days (all in days, rounded to 2 decimals), has_entitlement_row and legal_status. result.to_dict() gives the fields as a dict.

    Raises:
        FrameError: a frame lacks a required column, the person has more than one entitlement row for the year, the person has accrual rows but no entitlement row, or the label matches no
            label format.
        UserWarning: (a warning, not an error) as_of is after the last ledger period, so the balance is frozen at that month.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.core import fact
        >>> from halvaro.hr import holiday_balance
        >>> rate = fact("legal.DK.holiday.accrual_days_per_month").value
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2026/27"], "entitlement_days": [fact("legal.DK.holiday.annual_days").value],
        ...                     "carried_in_days": [3.0], "carry_over_agreement": [False]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2026/27", "2026/27"], "period": ["2026-09", "2026-10"],
        ...                     "accrued_days": [rate, rate], "taken_days": [0.0, 1.0]})
        >>> b = holiday_balance(ent, acc, "EMP-1", "2026/27", dt.date(2026, 10, 15))
        >>> b.balance_days == round(3.0 + 2 * rate - 1.0, 2)
        True
    """
    _need(ent, ["emp_key", "holiday_year", "entitlement_days", "carried_in_days", "carry_over_agreement"], "hr.holiday_entitlement")
    _need(acc, ["emp_key", "holiday_year", "period", "accrued_days", "taken_days"], "hr.holiday_accrual")
    c = _country_of_label(holiday_year)
    status = _legal_status(_ANNUAL.format(c=c), _ACCR.format(c=c))
    e = ent[(ent["emp_key"] == emp_key) & (ent["holiday_year"] == holiday_year)]
    if len(e) > 1:
        raise FrameError(f"{emp_key} has {len(e)} entitlement rows for {holiday_year}; expected 1")
    own = acc[(acc["emp_key"] == emp_key) & (acc["holiday_year"] == holiday_year)]
    if not len(e) and len(own):
        raise FrameError(f"{emp_key} has accrual rows for {holiday_year} but no entitlement row (see the missing_entitlement flag of holiday_ledger)")
    period = f"{as_of.year}-{as_of.month:02d}"
    if len(acc) and period > str(acc["period"].max()):
        warnings.warn(f"as_of {as_of} is after the last ledger period {acc['period'].max()}: the balance is frozen at that month", UserWarning, stacklevel=2)
    a = own[own["period"] <= period]
    accrued, taken = round(float(a["accrued_days"].sum()), 2), round(float(a["taken_days"].sum()), 2)
    row = e.iloc[0] if len(e) else None
    carried = float(row["carried_in_days"]) if row is not None else 0.0
    return HolidayBalance(emp_key=emp_key, holiday_year=holiday_year, as_of=as_of.isoformat(), entitlement_days=float(row["entitlement_days"]) if row is not None else 0.0,
                          carried_in_days=carried, carry_over_agreement=bool(row["carry_over_agreement"]) if row is not None else False,
                          accrued_days_ytd=accrued, taken_days_ytd=taken, balance_days=round(carried + accrued - taken, 2),
                          has_entitlement_row=row is not None, legal_status=status)


@function(sources=_ENT + _ACC, facts=_LABELS, oracle="py:tests/test_leave.py::test_ledger_never_negative_and_matches_leave_records")
def holiday_ledger(ent: pd.DataFrame, acc: pd.DataFrame) -> LedgerRows:
    """Use this when you need the month by month holiday balance of every person and holiday year, with flags for a negative balance, a missing entitlement row and an opening balance.

    Rule: balance = carried_in_days + running sum of (accrued_days - taken_days) in period order, per person and holiday year, rounded to 2 decimals. A ledger row without an entitlement row
    counts carried_in_days as 0 and is flagged missing_entitlement. negative is True when balance is below zero (bound of 1e-6 days).

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, carried_in_days, opening_balance.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.

    Returns:
        LedgerRows: an immutable sequence of LedgerRow, one per accrual row, sorted by emp_key, holiday_year, period. Fields of a row: emp_key (key), holiday_year (label), period (YYYY-MM),
        accrued_days (days), taken_days (days), balance (days), opening_balance (flag: carried_in_days is the start value of the data window), missing_entitlement (flag), negative (flag),
        legal_status (status of the facts). Every field carries a description and a unit (LedgerRow.columns()). result.to_frame() gives the DataFrame with these columns.

    Raises:
        FrameError: a frame lacks a required column, or the entitlement frame has several rows for one person and holiday year.

    Example:
        >>> import pandas as pd
        >>> from halvaro.hr import holiday_ledger
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2026/27"], "carried_in_days": [1.0], "opening_balance": [False]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2026/27", "2026/27"], "period": ["2026-09", "2026-10"],
        ...                     "accrued_days": [2.0, 2.0], "taken_days": [0.0, 6.0]})
        >>> ledger = holiday_ledger(ent, acc)
        >>> [row.balance for row in ledger], [row.negative for row in ledger]
        ([3.0, -1.0], [False, True])
        >>> ledger.to_frame().balance.tolist()
        [3.0, -1.0]
    """
    _need(ent, ["emp_key", "holiday_year", "carried_in_days", "opening_balance"], "hr.holiday_entitlement")
    _need(acc, ["emp_key", "holiday_year", "period", "accrued_days", "taken_days"], "hr.holiday_accrual")
    if ent.duplicated(["emp_key", "holiday_year"]).any():
        raise FrameError("hr.holiday_entitlement has several rows for one person and holiday year; expected 1")
    acc, ent = _numeric(acc, ["accrued_days", "taken_days"], "hr.holiday_accrual"), _numeric(ent, ["carried_in_days"], "hr.holiday_entitlement")
    a = acc.merge(ent[["emp_key", "holiday_year", "carried_in_days", "opening_balance"]], on=["emp_key", "holiday_year"], how="left", validate="many_to_one")
    a = a.sort_values(["emp_key", "holiday_year", "period"]).reset_index(drop=True)
    a["missing_entitlement"] = a["carried_in_days"].isna()
    a["opening_balance"] = a["opening_balance"].fillna(False).astype(bool)
    net = (a["accrued_days"] - a["taken_days"]).groupby([a["emp_key"], a["holiday_year"]]).cumsum()
    a["balance"] = (a["carried_in_days"].fillna(0.0) + net).round(2)
    a["negative"] = a["balance"] < -1e-6
    a["legal_status"] = _legal_status(*_LABELS)
    return LedgerRows.from_frame(a[["emp_key", "holiday_year", "period", "accrued_days", "taken_days", "balance", "opening_balance", "missing_entitlement", "negative", "legal_status"]])


@function(sources=_ENT, facts=_CAPS + _LABELS + (_DEADLINE_M, _DEADLINE_D), oracle="py:tests/test_leave.py::test_carry_in_caps")
def carry_over_position(ent: pd.DataFrame) -> CarryOverRows:
    """Use this when you need to compare the days carried into each holiday year with the cap that applies to the person, and see the headroom that is left.

    Rule: basis is "agreement" for a DK row whose carry_over_agreement flag is set, otherwise "default" (DE rows have the default only). cap is the cap fact of that basis. headroom = cap -
    carried_in_days, so a carry-in above its cap shows as negative headroom. at_cap is True when headroom is zero. An opening row (opening_balance True) is the start value of the data window:
    it has no cap and no headroom, and at_cap is False. For DE rows deadline is the date given by the deadline facts in the year of the label; DK rows have no deadline.

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, carried_in_days, carry_over_agreement, opening_balance.

    Returns:
        CarryOverRows: an immutable sequence of CarryOverRow, one per entitlement row. Fields of a row: emp_key, holiday_year, carried_in_days (days), carry_over_agreement (flag),
        opening_balance (flag), country (DK or DE), basis ("default" or "agreement"), cap (days, None on an opening row), headroom (days, None on an opening row), at_cap (flag),
        deadline (date, DE only, else None), legal_status (status of the facts). Every field carries a description and a unit (CarryOverRow.columns()). result.to_frame() gives the DataFrame.

    Raises:
        FrameError: the frame lacks a required column, or a holiday year label matches no label format.

    Example:
        >>> import pandas as pd
        >>> from halvaro.core import fact
        >>> from halvaro.hr import carry_over_position
        >>> cap = fact("legal.DK.holiday.carryover.default_max_days").value
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2026/27", "2026/27"], "carried_in_days": [cap, cap + 1],
        ...                     "carry_over_agreement": [False, False], "opening_balance": [False, False]})
        >>> position = carry_over_position(ent)
        >>> [row.headroom for row in position], [row.at_cap for row in position]
        ([0.0, -1.0], [True, False])
    """
    _need(ent, ["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement", "opening_balance"], "hr.holiday_entitlement")
    out = ent[["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement", "opening_balance"]].copy()
    out["country"] = out["holiday_year"].map(_country_of_label)
    cap = {"DK": float(fact(_CAP.format(c="DK")).value), "DE": float(fact(_CAP.format(c="DE")).value)}
    agr = float(fact(_AGR).value)
    out["basis"] = ["agreement" if (c == "DK" and a) else "default" for c, a in zip(out["country"], out["carry_over_agreement"])]
    out["cap"] = [agr if b == "agreement" else cap[c] for b, c in zip(out["basis"], out["country"])]
    opening = out["opening_balance"].astype(bool)
    out.loc[opening, "cap"] = float("nan")
    out["headroom"] = out["cap"] - out["carried_in_days"]
    out["at_cap"] = (out["headroom"].abs() < 1e-9) & ~opening
    m, d = fact(_DEADLINE_M).value, fact(_DEADLINE_D).value
    out["deadline"] = [dt.date(int(h[:4]), m, min(d, calendar.monthrange(int(h[:4]), m)[1])) if c == "DE" else None for h, c in zip(out["holiday_year"], out["country"])]
    out["legal_status"] = _legal_status(*_CAPS, *_LABELS, _DEADLINE_M, _DEADLINE_D)
    return CarryOverRows.from_frame(out.reset_index(drop=True))


@function(sources=_ENT + _ACC, facts=_CAPS + _LABELS, oracle="py:halvaro_gen/world/leave.py::Builder")
def carry_over_projection(ledger: LedgerRows | pd.DataFrame, ent: pd.DataFrame, *, tolerance: float = 0.05) -> CarryOverProjectionRows:
    """Use this when you need the carry-in that the next holiday year should start with, and whether the carry-in stored for it agrees.

    Rule: projected_carry_in = min(max(year_end_balance, 0), cap). year_end_balance is the balance of the last ledger period of the person and holiday year (the frame of holiday_ledger).
    cap is the cap of the closing year: the agreement cap for a DK person whose carry_over_agreement flag is set in that year, otherwise the default cap; a closing year without an entitlement
    row has the default. stored_carry_in is carried_in_days of the next holiday year (null when that year has no row). difference = projected_carry_in - stored_carry_in. matches is True when
    the difference is within `tolerance` days (null without a stored value). The tolerance of 0.05 days is a proposed policy value.

    Args:
        ledger: The result of holiday_ledger (LedgerRows), or a frame with emp_key, holiday_year, period, balance (for example its to_frame()).
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, carried_in_days, carry_over_agreement.
        tolerance: Largest difference in days that still counts as a match. A number of zero or more, not a bool.

    Returns:
        CarryOverProjectionRows: an immutable sequence of CarryOverProjectionRow, one per person and closing holiday year, sorted by emp_key and holiday_year. Fields of a row: emp_key,
        holiday_year, year_end_balance (days), country, next_holiday_year, basis, cap (days), projected_carry_in (days), stored_carry_in (days, None without a next year), difference (days, None
        without a stored value), matches (flag, None without a stored value), legal_status (status of the facts). Every field carries a description and a unit
        (CarryOverProjectionRow.columns()). result.to_frame() gives the DataFrame.

    Raises:
        FrameError: a frame lacks a required column, the entitlement frame has several rows for one person and holiday year, tolerance is not a number of zero or more, or a holiday year
            label matches no label format.

    Example:
        >>> import pandas as pd
        >>> from halvaro.core import fact
        >>> from halvaro.hr import carry_over_projection, holiday_ledger
        >>> cap = fact("legal.DK.holiday.carryover.default_max_days").value
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2026/27", "2027/28"], "carried_in_days": [0.0, cap],
        ...                     "carry_over_agreement": [False, False], "opening_balance": [False, False]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2026/27"], "period": ["2027-08"], "accrued_days": [cap + 3.0], "taken_days": [0.0]})
        >>> projection = carry_over_projection(holiday_ledger(ent, acc), ent)
        >>> projection[0].projected_carry_in == cap, projection[0].matches
        (True, True)
    """
    if isinstance(ledger, LedgerRows):
        ledger = ledger.to_frame()
    _need(ledger, ["emp_key", "holiday_year", "period", "balance"], "holiday_ledger frame")
    _need(ent, ["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement"], "hr.holiday_entitlement")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or tolerance < 0:
        raise FrameError("tolerance must be a number of days, zero or more")
    if ent.duplicated(["emp_key", "holiday_year"]).any():
        raise FrameError("hr.holiday_entitlement has several rows for one person and holiday year; expected 1")
    last = ledger.sort_values(["emp_key", "holiday_year", "period"]).drop_duplicates(["emp_key", "holiday_year"], keep="last")[["emp_key", "holiday_year", "balance"]]
    out = last.rename(columns={"balance": "year_end_balance"}).copy()
    out["country"] = out["holiday_year"].map(_country_of_label)

    def nxt(label: str, country: str) -> str:
        y = int(str(label)[:4]) + 1
        return str(fact(_FORMAT.format(c=country)).value).format(y=y, y2=f"{(y + 1) % 100:02d}")

    out["next_holiday_year"] = [nxt(h, c) for h, c in zip(out["holiday_year"], out["country"])]
    flag = ent.set_index(["emp_key", "holiday_year"])["carry_over_agreement"]
    agreement = [bool(flag.get((e, h), False)) and c == "DK" for e, h, c in zip(out["emp_key"], out["holiday_year"], out["country"])]
    cap = {"DK": float(fact(_CAP.format(c="DK")).value), "DE": float(fact(_CAP.format(c="DE")).value)}
    agr = float(fact(_AGR).value)
    out["basis"] = ["agreement" if a else "default" for a in agreement]
    out["cap"] = [agr if a else cap[c] for a, c in zip(agreement, out["country"])]
    out["projected_carry_in"] = [round(min(max(float(b), 0.0), c), 2) for b, c in zip(out["year_end_balance"], out["cap"])]
    stored = ent.set_index(["emp_key", "holiday_year"])["carried_in_days"]
    out["stored_carry_in"] = [float(stored.get((e, h), float("nan"))) for e, h in zip(out["emp_key"], out["next_holiday_year"])]
    out["difference"] = (out["projected_carry_in"] - out["stored_carry_in"]).round(2)
    out["matches"] = pd.array([pd.NA if pd.isna(d) else bool(abs(d) <= tolerance + 1e-9) for d in out["difference"]], dtype="boolean")
    out["legal_status"] = _legal_status(*_CAPS, *_LABELS)
    return CarryOverProjectionRows.from_frame(out.sort_values(["emp_key", "holiday_year"]).reset_index(drop=True))


@function(sources=("hr.employee.emp_key", "hr.employee.hire_date", "hr.employee.leave_date", "hr.leave_record.emp_key", "hr.leave_record.leave_type", "hr.leave_record.start",
                   "hr.leave_record.end") + _ACC, facts=(_ACCR.format(c="DK"), _ACCR.format(c="DE"), _WINDOW) + _LABELS + _START_FACTS,
          oracle="py:halvaro_gen/world/leave.py::Builder._month_accrual")
def accrual_expected(employee: pd.DataFrame, leave_record: pd.DataFrame, acc: pd.DataFrame, now: dt.date, *, tolerance: float = 0.01,
                     non_accruing_types: tuple[str, ...] = ("extended_leave",)) -> AccrualRows:
    """Use this when you need the holiday accrual a person should have per month, to compare with the ledger and find months that are missing or differ.

    Rule: expected_days = monthly rate of the country of the holiday year (legal fact) x employed days of the month / days of the month, rounded to 2 decimals. Employed days run from the hire
    date to the leave date or `now`, whichever comes first, minus the days inside leave records of `non_accruing_types`. The result is not scaled by fte. Months that should exist (from the
    start of the holiday year, the hire date or the window start, to the end of the holiday year, the leave date or `now`) and are missing in `acc` come back as rows with accrued_days null
    and missing_month True. `tolerance` and `non_accruing_types` are proposed policy values. Simplification: only extended_leave is non-accruing by default; the ledger of the data accrues
    during parental leave too, so pass non_accruing_types=("extended_leave", "parental") to test the rule that it does not (known-defects.md D11).

    Args:
        employee: Frame hr.employee with emp_key, hire_date, leave_date (null while employed).
        leave_record: Frame hr.leave_record with emp_key, leave_type, start, end.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days.
        now: Last day that counts as employed (the data date).
        tolerance: Largest difference in days between stored and expected accrual that counts as within tolerance.
        non_accruing_types: leave_type values whose days do not accrue.

    Returns:
        AccrualRows: an immutable sequence of AccrualRow sorted by emp_key, holiday_year, period. Fields of a row: emp_key, holiday_year, period (YYYY-MM), accrued_days (days, None on a missing
        month), expected_days (days), missing_month (flag), difference (days, accrued minus expected, None on a missing month), within_tolerance (flag), legal_status (status of the facts).
        Every field carries a description and a unit (AccrualRow.columns()). result.to_frame() gives the DataFrame.

    Raises:
        FrameError: a frame lacks a required column, a person of `acc` is not in `employee`, or a holiday year label matches no label format.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.core import fact
        >>> from halvaro.hr import accrual_expected
        >>> rate = fact("legal.DK.holiday.accrual_days_per_month").value
        >>> employee = pd.DataFrame({"emp_key": ["EMP-1"], "hire_date": [dt.date(2020, 1, 1)], "leave_date": [None]})
        >>> leave_record = pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2026/27"], "period": ["2026-10"], "accrued_days": [rate]})
        >>> out = accrual_expected(employee, leave_record, acc, dt.date(2026, 10, 31))
        >>> [r.period for r in out], [r.missing_month for r in out], [r.within_tolerance for r in out]
        (['2026-09', '2026-10'], [True, False], [False, True])
        >>> all(r.expected_days == round(rate, 2) for r in out)
        True
    """
    _need(employee, ["emp_key", "hire_date", "leave_date"], "hr.employee")
    _need(leave_record, ["emp_key", "leave_type", "start", "end"], "hr.leave_record")
    _need(acc, ["emp_key", "holiday_year", "period", "accrued_days"], "hr.holiday_accrual")
    _unique_key(employee, "emp_key", "hr.employee")
    acc = _numeric(acc, ["accrued_days"], "hr.holiday_accrual")
    unknown = sorted(set(acc["emp_key"]) - set(employee["emp_key"]))
    if unknown:
        raise FrameError(f"{len(unknown)} people of the accrual frame are not in hr.employee (for example {unknown[0]})")
    emp = employee.set_index("emp_key")[["hire_date", "leave_date"]]
    unpaid: dict[Any, list[tuple[pd.Timestamp, pd.Timestamp]]] = {}
    for r in cast(Any, leave_record[leave_record["leave_type"].isin(list(non_accruing_types))].itertuples()):
        unpaid.setdefault(r.emp_key, []).append((pd.Timestamp(r.start), pd.Timestamp(r.end)))
    rate = {c: float(fact(_ACCR.format(c=c)).value) for c in ("DK", "DE")}
    nowt, w0 = pd.Timestamp(now), pd.Timestamp(fact(_WINDOW).value)

    def expected_days(emp_key: str, label: str, period: str) -> float:
        y, m = int(period[:4]), int(period[5:7])
        ms = pd.Timestamp(y, m, 1)
        me = ms + pd.offsets.MonthEnd(0)
        hire = pd.Timestamp(cast(Any, emp.at[emp_key, "hire_date"]))
        leave: Any = emp.at[emp_key, "leave_date"]
        lo, hi = max(ms, hire), min(me, pd.Timestamp(leave) if pd.notna(leave) else pd.Timestamp.max, nowt)
        days = max(0, (hi - lo).days + 1)
        for s, e in unpaid.get(emp_key, []):
            a, b = max(lo, s), min(hi, e)
            if b >= a:
                days -= (b - a).days + 1
        return round(rate[_country_of_label(label)] * max(0, days) / ((me - ms).days + 1), 2)

    out = acc[["emp_key", "holiday_year", "period", "accrued_days"]].copy()
    out["expected_days"] = [expected_days(r.emp_key, r.holiday_year, r.period) for r in cast(Any, out.itertuples())]
    out["missing_month"] = False
    stored = set(map(tuple, out[["emp_key", "holiday_year", "period"]].to_numpy()))
    extra = []
    for k, label in out[["emp_key", "holiday_year"]].drop_duplicates().itertuples(index=False):
        y0, y1 = holiday_year_bounds(label)
        leave_k: Any = emp.at[k, "leave_date"]
        a0 = max(pd.Timestamp(y0), pd.Timestamp(cast(Any, emp.at[k, "hire_date"])), w0)
        a1 = min(pd.Timestamp(y1), pd.Timestamp(leave_k) if pd.notna(leave_k) else pd.Timestamp.max, nowt)
        for p in pd.period_range(a0, a1, freq="M").strftime("%Y-%m") if a1 >= a0 else []:
            if (k, label, p) not in stored:
                extra.append({"emp_key": k, "holiday_year": label, "period": p, "accrued_days": float("nan"), "expected_days": expected_days(k, label, p), "missing_month": True})
    if extra:
        out = pd.concat([out, pd.DataFrame(extra)], ignore_index=True)
    out["difference"] = (out["accrued_days"] - out["expected_days"]).round(4)
    out["within_tolerance"] = (out["difference"].abs() <= tolerance + 1e-9) & ~out["missing_month"]
    out["legal_status"] = _legal_status(*(_ACCR.format(c=c) for c in ("DK", "DE")), *_LABELS)
    return AccrualRows.from_frame(out.sort_values(["emp_key", "holiday_year", "period"]).reset_index(drop=True))


@function(sources=("hr.leave_record.emp_key", "hr.leave_record.leave_type", "hr.leave_record.days", "hr.leave_record.end") + _ACC, facts=_START_FACTS + _LABELS,
          oracle="py:tests/test_leave.py::test_ledger_never_negative_and_matches_leave_records")
def leave_vs_ledger(leave_record: pd.DataFrame, acc: pd.DataFrame, now: dt.date, *, total_tolerance_days: float = 25.0) -> LeaveLedgerRows:
    """Use this when you need to check that the holiday leave records agree with the days taken in the ledger, per person and holiday year.

    Rule: holiday leave records (leave_type "holiday") that ended on or before `now` are placed in the holiday year of their end date, using the country of the person (read from the label of
    the person in `acc`), and summed per person and holiday year as leave_days. taken_days is the sum of taken_days in `acc`. difference = taken_days - leave_days. total_difference_days is the
    sum of all differences (the same value on every row) and within_total_tolerance is True when its size is at most `total_tolerance_days`. A record that straddles `now` is left out whole,
    while the ledger counts its days up to `now`. `total_tolerance_days` is a proposed policy value.

    Args:
        leave_record: Frame hr.leave_record with emp_key, leave_type, days, end.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, taken_days.
        now: Last day that counts (the data date).
        total_tolerance_days: Largest size of the total difference, in days, that counts as within tolerance.

    Returns:
        LeaveLedgerRows: an immutable sequence of LeaveLedgerRow sorted by emp_key, holiday_year. Fields of a row: emp_key, holiday_year (None for a leave record of a person without ledger rows),
        leave_days (days), taken_days (days), difference (days), total_difference_days (days), within_total_tolerance (flag), legal_status (status of the facts). Every field carries a
        description and a unit (LeaveLedgerRow.columns()). result.to_frame() gives the DataFrame.

    Raises:
        FrameError: a frame lacks a required column, or a holiday year label in `acc` matches no label format.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.hr import leave_vs_ledger
        >>> leave_record = pd.DataFrame({"emp_key": ["EMP-1"], "leave_type": ["holiday"], "days": [3], "end": [dt.date(2026, 10, 9)]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2026/27", "2026/27"], "period": ["2026-09", "2026-10"], "taken_days": [1.0, 2.0]})
        >>> out = leave_vs_ledger(leave_record, acc, dt.date(2026, 11, 30))
        >>> [r.holiday_year for r in out], [r.difference for r in out], [r.within_total_tolerance for r in out]
        (['2026/27'], [0.0], [True])
    """
    _need(leave_record, ["emp_key", "leave_type", "days", "end"], "hr.leave_record")
    _need(acc, ["emp_key", "holiday_year", "taken_days"], "hr.holiday_accrual")
    country = acc.drop_duplicates("emp_key").set_index("emp_key")["holiday_year"].map(_country_of_label)
    h = leave_record[(leave_record["leave_type"] == "holiday") & (pd.to_datetime(leave_record["end"]) <= pd.Timestamp(now))].copy()
    h["country"] = h["emp_key"].map(country)
    h["holiday_year"] = [holiday_year_label(c, pd.Timestamp(e).date()) if isinstance(c, str) else None for c, e in zip(h["country"], h["end"])]
    leave = h.groupby(["emp_key", "holiday_year"], dropna=False)["days"].sum().rename("leave_days").reset_index()
    taken = acc.groupby(["emp_key", "holiday_year"])["taken_days"].sum().reset_index()
    out = leave.merge(taken, on=["emp_key", "holiday_year"], how="outer").fillna({"leave_days": 0.0, "taken_days": 0.0})
    out["difference"] = (out["taken_days"] - out["leave_days"]).round(2)
    total = float(out["difference"].sum())
    out["total_difference_days"] = total
    out["within_total_tolerance"] = abs(total) <= total_tolerance_days
    out["legal_status"] = _legal_status(*_START_FACTS, *_LABELS)
    return LeaveLedgerRows.from_frame(out.sort_values(["emp_key", "holiday_year"], na_position="last").reset_index(drop=True))


@function(sources=_ENT, facts=(*_LABELS, "policy.holiday.high_carry_over_days"))
def high_carry_over(ent: pd.DataFrame, holiday_year: str = "2026/27", country: str = "DK", threshold: float | PolicyDefault = PolicyDefault("policy.holiday.high_carry_over_days")) -> HighCarryOverRows:
    """Use this when you need the people who carry more holiday days into a holiday year than a threshold, so that a person can look at each of them.

    Rule: rows of the holiday year whose carried_in_days is strictly above the threshold, opening rows left out. The default threshold is the fact policy.holiday.high_carry_over_days (status
    proposed). When the default is used the result carries policy_status with the status of that fact (by fact id); a number given by the caller is used as it is and policy_status is empty. The flag is a hint for a look at one
    person, not a limit, and it is meant for the country given (default DK).

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, carried_in_days, carry_over_agreement, opening_balance.
        holiday_year: Holiday year label to look at.
        country: "DK" or "DE". The label must be a label of this country.
        threshold: Days. Carried-in days above this value are listed. Default: the policy fact.

    Returns:
        HighCarryOverRows: an immutable sequence of HighCarryOverRow sorted by emp_key. Fields of a row: emp_key, holiday_year, carried_in_days (days), carry_over_agreement (flag),
        legal_status (status of the facts). Every field carries a description and a unit (HighCarryOverRow.columns()). result.to_frame() gives the DataFrame; result.policy_status is the
        status of the policy fact behind a default threshold.

    Raises:
        FrameError: the frame lacks a required column, or holiday_year is not a label of the given country.

    Example:
        >>> import pandas as pd
        >>> from halvaro.hr import high_carry_over
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2026/27", "2026/27"], "carried_in_days": [9.0, 2.0],
        ...                     "carry_over_agreement": [True, False], "opening_balance": [False, False]})
        >>> [row.emp_key for row in high_carry_over(ent, threshold=3.0)]
        ['EMP-1']
        >>> from halvaro.core import fact
        >>> dict(high_carry_over(ent).policy_status) == {'policy.holiday.high_carry_over_days': fact('policy.holiday.high_carry_over_days').status}
        True
    """
    _need(ent, ["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement", "opening_balance"], "hr.holiday_entitlement")
    if _country_of_label(holiday_year) != country:
        raise FrameError(f"holiday year {holiday_year!r} is not a {country} label")
    used: dict[str, str] = {}
    threshold = policy_number(threshold, used)
    r = ent[(ent["holiday_year"] == holiday_year) & ~ent["opening_balance"].astype(bool) & (ent["carried_in_days"] > threshold)]
    out = r[["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement"]].sort_values("emp_key").reset_index(drop=True)
    out["legal_status"] = _legal_status(*_LABELS)
    return HighCarryOverRows.from_frame(out, policy_status=used)


# ---- Lapse at the end of the Danish taking period (since 1.1.0, harvested from the HR case desk, issue #833) ----------------------------------------------------------------------------

_LEAVE = ("hr.leave_record.emp_key", "hr.leave_record.leave_type", "hr.leave_record.status", "hr.leave_record.start", "hr.leave_record.end", "hr.leave_record.days",
          "hr.leave_record.lv_key")
_REVIEW = "policy.holiday.high_carry_over_days"
_LAPSE_FACTS = (_CAP.format(c="DK"), _AGR, *_START_FACTS, *_LABELS)
_EPS = 0.005                    # a number of days under half a hundredth is zero (the ledger holds two decimals)
LAPSE_FLAGS = ("dropped", "house_rule", "review_list", "approved_after")
_OPTION_RULES = {"plan": ("dk/ferieloven/p-0006",), "transfer": ("dk/ferieloven/p-0021",), "payout": ("dk/ferieloven/p-0023", "dk/ferieloven/p-0024"),
                 "nothing": ("dk/ferieloven/p-0034",)}


def _r2(x: float) -> float:
    """Days to two decimals, half up, as the ledger and the database round."""
    return float(Decimal(repr(float(x))).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _r1(x: float) -> float:
    """Days to one decimal, half up, from their two-decimal value (592.55 is 592.6, as PostgreSQL rounds a numeric)."""
    return float(Decimal(str(_r2(x))).quantize(Decimal("0.1"), ROUND_HALF_UP))


def _dsum(values: Iterable[float]) -> float:
    """A sum of day counts without float drift: each to two decimals, added exactly."""
    return float(sum((Decimal(str(_r2(v))) for v in values), Decimal(0)))


def _weekdays(a: dt.date, b: dt.date) -> int:
    """Monday to Friday from a to b, both included (0 when b is before a)."""
    if b < a:
        return 0
    n = (b - a).days + 1
    full, rest = divmod(n, 7)
    return full * 5 + sum(1 for i in range(rest) if (a + dt.timedelta(days=full * 7 + i)).weekday() < 5)


def _dk_label(label: str) -> None:
    if _country_of_label(label) != "DK":
        raise FrameError(f"holiday year {label!r} is not a DK label; the lapse functions cover the Danish taking period only")


@function(since="1.1.0", facts=_START_FACTS + _LABELS, oracle="py:../libs/halvaro-hr/tests/test_holiday_lapse.py::test_taking_deadline_by_hand")
def taking_deadline(holiday_year: str, taking_months: int) -> dt.date:
    """Use this when you need the last day of the taking period of a Danish holiday year.

    Rule: the taking period is the holiday year plus the following months (ferieloven § 6 stk. 1); the deadline is the last day of the month that lies taking_months after the last month of
    the holiday year (holiday_year_bounds). The number of months is given by the caller, read from the law; the library holds no fact for it.

    Args:
        holiday_year: Danish holiday year label, for example "2025/26".
        taking_months: Months of the taking period after the holiday year, 0 or more.

    Returns:
        The deadline as a date.

    Raises:
        FrameError: the label is not a Danish label, or taking_months is negative.

    Example:
        >>> from halvaro.hr import holiday_year_bounds, taking_deadline
        >>> last_day = holiday_year_bounds("2025/26")[1]
        >>> taking_deadline("2025/26", 0) == last_day
        True
        >>> taking_deadline("2025/26", 4) > last_day
        True
    """
    _dk_label(holiday_year)
    if isinstance(taking_months, bool) or not isinstance(taking_months, int) or taking_months < 0:
        raise FrameError(f"taking_months must be a whole number of 0 or more, it is {taking_months!r}")
    last = holiday_year_bounds(holiday_year)[1]
    m = last.month - 1 + taking_months
    y, m = last.year + m // 12, m % 12 + 1
    return dt.date(y, m, calendar.monthrange(y, m)[1])


@function(since="1.1.0", sources=_LEAVE, oracle="py:../libs/halvaro-hr/tests/test_holiday_lapse.py::test_planned_split_by_hand")
def planned_holiday_split(leave: pd.DataFrame, emp_key: str, deadline: dt.date | None, as_of: dt.date) -> PlannedHolidaySplit:
    """Use this when you need a person's approved holiday after a date, split into the days on or before a deadline and the days after it.

    Rule: approved holiday records (leave_type holiday, status approved) that end after as_of are counted. A record that ends on or before the deadline counts all its days before it, one
    that starts after it counts all after it. A record across the deadline counts its days from its start, one per weekday: min(days, weekdays from start to the deadline) fall before it.
    A public holiday before the deadline is not taken out. Without a deadline every day counts as after it.

    Args:
        leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days; lv_key is used when present.
        emp_key: Key of the person (EMP-).
        deadline: Last day of the taking period, or None when it is not known.
        as_of: Records that end on or before this date are left out.

    Returns:
        PlannedHolidaySplit: emp_key, deadline (ISO text or None), before_deadline_days, after_deadline_days (days, 2 decimals) and records, one PlannedHolidayRow per counted record
        (lv_key, start, end, days, before_deadline_days, after_deadline_days).

    Raises:
        FrameError: the frame lacks a required column.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.hr import planned_holiday_split
        >>> leave = pd.DataFrame({"emp_key": ["EMP-1"], "leave_type": ["holiday"], "status": ["approved"], "start": [dt.date(2026, 12, 28)],
        ...                       "end": [dt.date(2027, 1, 4)], "days": [5.0]})
        >>> s = planned_holiday_split(leave, "EMP-1", dt.date(2026, 12, 31), dt.date(2026, 11, 30))
        >>> s.before_deadline_days, s.after_deadline_days
        (4.0, 1.0)
    """
    _need(leave, ["emp_key", "leave_type", "status", "start", "end", "days"], "hr.leave_record")
    rows = leave[(leave["emp_key"] == emp_key) & (leave["leave_type"] == "holiday") & (leave["status"] == "approved")]
    before = after = 0.0
    out = []
    has_key = "lv_key" in rows.columns
    for r in rows.to_dict("records"):
        start, end, days = pd.Timestamp(r["start"]).date(), pd.Timestamp(r["end"]).date(), float(r["days"])
        if end <= as_of:
            continue
        if deadline is None or start > deadline:
            b = 0.0
        elif end <= deadline:
            b = days
        else:
            b = min(days, float(_weekdays(start, deadline)))
        before, after = before + b, after + days - b
        out.append(PlannedHolidayRow(lv_key=str(r["lv_key"]) if has_key and r["lv_key"] is not None else None, start=start.isoformat(), end=end.isoformat(), days=days,
                                     before_deadline_days=_r2(b), after_deadline_days=_r2(days - b)))
    return PlannedHolidaySplit(emp_key=emp_key, deadline=deadline.isoformat() if deadline else None, before_deadline_days=_r2(before), after_deadline_days=_r2(after),
                               records=tuple(out))


def _next_label(label: str) -> str:
    return holiday_year_label("DK", holiday_year_bounds(label)[1] + dt.timedelta(days=1))


def _lapse_flags(p: dict[str, Any], fifth: float, review: float) -> tuple[str, ...]:
    """The keys of the four flags in their order: dropped by the HR data, carried beyond the law, above the review threshold, approved after the deadline while days are at risk."""
    keys = []
    if p["system_dropped"] > 0.1:
        keys.append("dropped")
    if p["system_carried"] > fifth + 1e-9:
        keys.append("house_rule")
    if p["system_carried"] > review + 1e-9:
        keys.append("review_list")
    if p["planned_after_deadline"] > 0 and p["at_risk_days"] > 0:
        keys.append("approved_after")
    return tuple(keys)


@function(since="1.1.0", sources=_ENT + _ACC + _LEAVE + ("hr.holiday_entitlement.entitlement_days",), facts=_LAPSE_FACTS + (_REVIEW,),
          oracle="py:../libs/halvaro-hr/tests/test_holiday_lapse.py::test_lapse_position_by_hand")
def lapse_position(ent: pd.DataFrame, acc: pd.DataFrame, leave: pd.DataFrame, emp_key: str, holiday_year: str, as_of: dt.date, taking_months: int | None,
                   review_threshold: float | PolicyDefault = PolicyDefault(_REVIEW)) -> LapsePosition:
    """Use this when you need what is left of one person's Danish holiday year at a date under the law, what is at risk at the deadline, and what the HR system dropped.

    Rule: year_end_balance is holiday_balance at the last day of the holiday year. taken_since is the taken days of the next holiday year up to the month of as_of. Old days are used first:
    open_old_days = max(year_end_balance - taken_since, 0). Approved holiday after as_of is split at the deadline (planned_holiday_split). The fifth-week fact
    (legal.DK.holiday.carryover.default_max_days) bounds what a transfer or payout can save: fifth_week_days = min(max(open - planned_before, 0), fact) and
    at_risk_days = max(open - planned_before - fact, 0). system_carried is carried_in_days of the next year's row and system_dropped = max(year_end_balance - system_carried, 0).
    Flags: dropped (more than 0.1 day dropped), house_rule (carried more than the fifth-week fact), review_list (carried more than the review threshold), approved_after (approved days after
    the deadline while days are at risk). All days are rounded to 2 decimals half up.

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, entitlement_days, carried_in_days, carry_over_agreement.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.
        leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days.
        emp_key: Key of the person (EMP-).
        holiday_year: Danish holiday year label whose taking period is looked at, for example "2025/26".
        as_of: The date of the data.
        taking_months: Months of the taking period after the holiday year (ferieloven § 6 stk. 1), or None when not known: the deadline is then None and every approved day counts as after it.
        review_threshold: Days. Carried-in days above this set the review_list flag. Default: the policy fact policy.holiday.high_carry_over_days.

    Returns:
        LapsePosition, a frozen model whose fields carry a description and a unit (LapsePosition.columns()): emp_key, holiday_year, next_holiday_year, as_of; the year end parts
        year_end_carried_in_days, year_end_accrued_days, year_end_taken_days and year_end_balance; taken_since, open_old_days, planned_before_deadline, planned_after_deadline,
        fifth_week_days, at_risk_days, system_carried, system_dropped (days); carry_over_agreement (flag); deadline (ISO text or None), days_left (or None); flags (keys); planned (the
        records, PlannedHolidayRow); fifth_week_cap_days and review_threshold_days (the values used); legal_status. result.to_dict() gives the fields as a dict.

    Raises:
        FrameError: a frame lacks a required column, the label is not a Danish label, or holiday_balance refuses the frames.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.core import fact
        >>> from halvaro.hr import lapse_position
        >>> fifth = fact("legal.DK.holiday.carryover.default_max_days").value
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2025/26", "2026/27"], "entitlement_days": [25.0, 25.0],
        ...                     "carried_in_days": [0.0, 10.0], "carry_over_agreement": [False, True]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [16.76], "taken_days": [0.0]})
        >>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
        >>> p = lapse_position(ent, acc, leave, "EMP-1", "2025/26", dt.date(2026, 11, 30), 4)
        >>> p.open_old_days, p.system_dropped
        (16.76, 6.76)
        >>> p.at_risk_days == round(16.76 - fifth, 2)
        True
    """
    _dk_label(holiday_year)
    _need(ent, ["emp_key", "holiday_year", "carried_in_days", "carry_over_agreement"], "hr.holiday_entitlement")
    _need(acc, ["emp_key", "holiday_year", "period", "taken_days"], "hr.holiday_accrual")
    used: dict[str, str] = {}
    review = float(policy_number(review_threshold, used))
    fifth = float(fact(_CAP.format(c="DK")).value)
    last = holiday_year_bounds(holiday_year)[1]
    nxt = _next_label(holiday_year)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)        # the year end lies inside the ledger; a frozen-balance warning does not apply to it
        hb = holiday_balance(ent, acc, emp_key, holiday_year, last)
    yeb = _r2(hb.balance_days)
    period_to = f"{as_of.year}-{as_of.month:02d}"
    mine = acc[(acc["emp_key"] == emp_key) & (acc["holiday_year"] == nxt) & (acc["period"] <= period_to)]
    taken_since = _r2(float(mine["taken_days"].sum()))
    open_old = _r2(max(yeb - taken_since, 0.0))
    deadline = taking_deadline(holiday_year, taking_months) if taking_months is not None else None
    split = planned_holiday_split(leave, emp_key, deadline, as_of)
    before, after = split.before_deadline_days, split.after_deadline_days
    row = ent[(ent["emp_key"] == emp_key) & (ent["holiday_year"] == nxt)]
    carried = _r2(float(row["carried_in_days"].iloc[0])) if len(row) else 0.0
    values: dict[str, Any] = {
        "emp_key": emp_key, "holiday_year": holiday_year, "next_holiday_year": nxt, "as_of": as_of.isoformat(),
        "year_end_carried_in_days": _r2(hb.carried_in_days), "year_end_accrued_days": _r2(hb.accrued_days_ytd), "year_end_taken_days": _r2(hb.taken_days_ytd),
        "year_end_balance": yeb, "taken_since": taken_since, "open_old_days": open_old, "planned_before_deadline": before, "planned_after_deadline": after,
        "fifth_week_days": _r2(min(max(open_old - before, 0.0), fifth)), "at_risk_days": _r2(max(open_old - before - fifth, 0.0)),
        "system_carried": carried, "system_dropped": _r2(max(yeb - carried, 0.0)),
        "carry_over_agreement": bool(row["carry_over_agreement"].iloc[0]) if len(row) else False,
        "deadline": deadline.isoformat() if deadline else None, "days_left": (deadline - as_of).days if deadline else None,
        "planned": split.records, "fifth_week_cap_days": fifth, "review_threshold_days": review,
        "legal_status": combine_status([hb.legal_status, _legal_status(_CAP.format(c="DK"), *_START_FACTS, *_LABELS)]),
    }
    values["flags"] = _lapse_flags(values, fifth, review)
    return LapsePosition(**values)


@function(since="1.1.0", sources=_ENT + _ACC + _LEAVE + ("hr.holiday_entitlement.entitlement_days", "hr.holiday_entitlement.opening_balance"), facts=_LAPSE_FACTS + (_REVIEW,),
          oracle="py:../libs/halvaro-hr/repo_tests/test_holiday_lapse_release.py::test_section_10_values")
def lapse_positions(ent: pd.DataFrame, acc: pd.DataFrame, leave: pd.DataFrame, emp_keys: Sequence[str], holiday_year: str, as_of: dt.date, taking_months: int | None,
                    review_threshold: float | PolicyDefault = PolicyDefault(_REVIEW)) -> LapsePositions:
    """Use this when you need lapse_position for a group of people, for example every active employee of one legal entity.

    Rule: lapse_position for every key of emp_keys that has an entitlement row of the holiday year that is not an opening row; other keys are left out. The order is the order of emp_keys.

    Args:
        ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, entitlement_days, carried_in_days, carry_over_agreement, opening_balance.
        acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.
        leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days.
        emp_keys: Keys of the people to look at (EMP-).
        holiday_year: Danish holiday year label, for example "2025/26".
        as_of: The date of the data.
        taking_months: Months of the taking period after the holiday year, or None when not known.
        review_threshold: Days. Default: the policy fact policy.holiday.high_carry_over_days.

    Returns:
        LapsePositions: an immutable sequence of LapsePosition with the fields of lapse_position (emp_key, holiday_year, next_holiday_year, as_of, year_end_carried_in_days,
        year_end_accrued_days, year_end_taken_days, year_end_balance, taken_since, open_old_days, planned_before_deadline, planned_after_deadline, fifth_week_days, at_risk_days,
        system_carried, system_dropped, carry_over_agreement, deadline, days_left, flags, planned, fifth_week_cap_days, review_threshold_days, legal_status). result.to_frame() gives a
        DataFrame and result.policy_status the status of the review threshold fact when its default was used.

    Raises:
        FrameError: a frame lacks a required column or the label is not a Danish label.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.hr import lapse_positions
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "entitlement_days": [25.0, 25.0],
        ...                     "carried_in_days": [0.0, 0.0], "carry_over_agreement": [False, False], "opening_balance": [False, True]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [3.0], "taken_days": [0.0]})
        >>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
        >>> [p.emp_key for p in lapse_positions(ent, acc, leave, ["EMP-1", "EMP-2", "EMP-3"], "2025/26", dt.date(2026, 11, 30), 4)]
        ['EMP-1']
    """
    _dk_label(holiday_year)
    _need(ent, ["emp_key", "holiday_year", "opening_balance"], "hr.holiday_entitlement")
    keep = set(ent[(ent["holiday_year"] == holiday_year) & (~ent["opening_balance"].astype(bool))]["emp_key"])
    used: dict[str, str] = {}
    review = float(policy_number(review_threshold, used))
    out = [lapse_position(ent, acc, leave, k, holiday_year, as_of, taking_months, review) for k in emp_keys if k in keep]
    return LapsePositions(out, policy_status=used)


def _flag_counts(ps: Sequence[LapsePosition]) -> tuple[LapseFlagCount, ...]:
    counts = {k: sum(1 for p in ps if k in p.flags) for k in LAPSE_FLAGS}
    return tuple(LapseFlagCount(flag=k, people=n) for k, n in counts.items() if n)


@function(since="1.1.0", oracle="py:../libs/halvaro-hr/repo_tests/test_holiday_lapse_release.py::test_section_10_values")
def lapse_summary(positions: Sequence[LapsePosition], departments: Mapping[str, str], department: str | None = None, bins: Sequence[float] = (5, 10)) -> LapseSummary:
    """Use this when you need counts and days over a list of lapse positions, in total and per department.

    Rule: people_open, open_days, median_open and max_open are over the people with open days (at least 0.005 day); people over a bin have open days strictly above it; people at risk have
    at least 0.005 day at risk; people dropped have more than 0.1 day dropped. Sums are exact over the two-decimal values; median, max and the department average are to 1 decimal half up.
    The bins are report bins, not legal values.

    Args:
        positions: Results of lapse_position or lapse_positions.
        departments: Department name by emp_key; a person not in it counts as 'unknown'.
        department: Only the people of this department; None, '' or 'all' for everyone.
        bins: Report bins in days (default 5 and 10).

    Returns:
        LapseSummary, a frozen model whose fields carry a description and a unit (LapseSummary.columns()): department (the filter or None), people, people_open, open_days,
        median_open, max_open, people_over ((bin, people) pairs), people_at_risk, at_risk_days, people_dropped, dropped_days, people_with_agreement, flags (LapseFlagCount: flag,
        people) and by_department (DepartmentLapse: department, people, people_open, open_days, average_open, people_at_risk, at_risk_days, flags).

    Raises:
        FrameError: an item of positions is not a LapsePosition.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.hr import lapse_positions, lapse_summary
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "entitlement_days": [25.0, 25.0],
        ...                     "carried_in_days": [0.0, 0.0], "carry_over_agreement": [False, False], "opening_balance": [False, False]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "period": ["2026-08", "2026-08"],
        ...                     "accrued_days": [3.0, 0.0], "taken_days": [0.0, 0.0]})
        >>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
        >>> ps = lapse_positions(ent, acc, leave, ["EMP-1", "EMP-2"], "2025/26", dt.date(2026, 11, 30), 4)
        >>> s = lapse_summary(ps, {"EMP-1": "Service", "EMP-2": "Service"})
        >>> s.people, s.people_open, s.open_days
        (2, 1, 3.0)
    """
    wrong = [type(p).__name__ for p in positions if not isinstance(p, LapsePosition)]
    if wrong:
        raise FrameError(f"lapse_summary needs LapsePosition items, got {wrong[0]}")
    ps = [p for p in positions if department in (None, "", "all") or departments.get(p.emp_key) == department]
    open_ps = [p for p in ps if p.open_old_days > _EPS]
    risk = [p for p in ps if p.at_risk_days > _EPS]
    by: dict[str, list[LapsePosition]] = {}
    for p in ps:
        by.setdefault(departments.get(p.emp_key, "unknown"), []).append(p)
    rows = []
    for name, group in by.items():
        o = [p for p in group if p.open_old_days > _EPS]
        rows.append(DepartmentLapse(department=name, people=len(group), people_open=len(o), open_days=_r2(_dsum(p.open_old_days for p in o)),
                                    average_open=_r1(_dsum(p.open_old_days for p in o) / len(o)) if o else 0.0,
                                    people_at_risk=sum(1 for p in group if p.at_risk_days > _EPS), at_risk_days=_r2(_dsum(p.at_risk_days for p in group)),
                                    flags=_flag_counts(group)))
    rows.sort(key=lambda r: (-r.at_risk_days, -r.open_days, r.department))
    dropped = [p for p in ps if p.system_dropped > 0.1]
    return LapseSummary(
        department=None if department in (None, "", "all") else department, people=len(ps), people_open=len(open_ps),
        open_days=_r2(_dsum(p.open_old_days for p in open_ps)), median_open=_r1(median([p.open_old_days for p in open_ps])) if open_ps else 0.0,
        max_open=_r1(max((p.open_old_days for p in open_ps), default=0.0)),
        people_over=tuple((float(b), sum(1 for p in ps if p.open_old_days > b)) for b in bins),
        people_at_risk=len(risk), at_risk_days=_r2(_dsum(p.at_risk_days for p in risk)),
        people_dropped=len(dropped), dropped_days=_r2(_dsum(p.system_dropped for p in dropped)),
        people_with_agreement=sum(1 for p in ps if p.carry_over_agreement), flags=_flag_counts(ps), by_department=tuple(rows))


@function(since="1.1.0", facts=(_CAP.format(c="DK"),), oracle="py:../libs/halvaro-hr/tests/test_holiday_lapse.py::test_handler_options_by_hand")
def handler_options(position: LapsePosition) -> tuple[HandlerOption, ...]:
    """Use this when you need the days each option of a holiday handler settles for one person's lapse position.

    Rule: plan holiday before the deadline settles up to open_old_days (ferieloven § 6); a written transfer agreement settles fifth_week_days (§ 21); a payout settles fifth_week_days
    (§§ 23 and 24); doing nothing leaves at_risk_days to go to the holiday fund after the deadline (§ 34). No recommendation: the handler decides.

    Args:
        position: A result of lapse_position.

    Returns:
        A tuple of four HandlerOption in the order plan, transfer, payout, nothing; each with key, settles_days (days), deadline (ISO text or None) and rules (the ids of the
        provisions in kb-dk-law-hr).

    Raises:
        FrameError: position is not a LapsePosition.

    Example:
        >>> import datetime as dt
        >>> import pandas as pd
        >>> from halvaro.hr import handler_options, lapse_position
        >>> ent = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "entitlement_days": [25.0], "carried_in_days": [0.0], "carry_over_agreement": [False]})
        >>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [3.0], "taken_days": [0.0]})
        >>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
        >>> [(o.key, o.settles_days) for o in handler_options(lapse_position(ent, acc, leave, "EMP-1", "2025/26", dt.date(2026, 11, 30), 4))][0]
        ('plan', 3.0)
    """
    if not isinstance(position, LapsePosition):
        raise FrameError(f"handler_options needs a LapsePosition, got {type(position).__name__}")
    p = position
    return (HandlerOption(key="plan", settles_days=p.open_old_days, deadline=p.deadline, rules=_OPTION_RULES["plan"]),
            HandlerOption(key="transfer", settles_days=p.fifth_week_days, deadline=p.deadline, rules=_OPTION_RULES["transfer"]),
            HandlerOption(key="payout", settles_days=p.fifth_week_days, deadline=p.deadline, rules=_OPTION_RULES["payout"]),
            HandlerOption(key="nothing", settles_days=p.at_risk_days, deadline=p.deadline, rules=_OPTION_RULES["nothing"]))
