"""Edges of the most used functions of halvaro-grid, table driven on small hand made frames (no release): the rules of the docstrings at their boundaries (a value equal to a limit, a gap equal to the
merge gap, a day of 23 hours), and four properties of every function: an empty frame gives an empty result or a typed error, the order of the rows changes nothing, a duplicated row gives a typed error
or the same result, and the input frame is not changed."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest
from halvaro import grid
from halvaro.core import Context
from halvaro.core.errors import FrameError, HalvaroError

CTX = Context(stage="month12", role="analyst")
T0 = pd.Timestamp("2026-01-01 00:00")


def sensor_frame(**kw) -> pd.DataFrame:
    base = {"sns_key": ["S1", "S2"], "net_key": ["NET-1", "NET-2"], "zone_key": ["ZONE-0001", "ZONE-0002"], "sensor_type": ["load_percent"] * 2, "interval_s": [3600] * 2,
            "critical_role": ["root_pump"] * 2, "rated_value": [100.0] * 2, "station_key": ["W1"] * 2, "install_date": [dt.date(2025, 12, 1)] * 2, "limit_high": [100.0] * 2, "limit_low": [np.nan] * 2,
            "limit_high_crit": [120.0] * 2, "limit_low_crit": [np.nan] * 2, "alarm_min_duration_s": [7200] * 2, "alarm_merge_gap_s": [10800] * 2}
    base.update({k: v if isinstance(v, list) else [v] * 2 for k, v in kw.items()})
    return pd.DataFrame(base)


def samples(values, key="S1", start=T0, flags=None, freq="h") -> pd.DataFrame:
    n = len(values)
    return pd.DataFrame({"sns_key": key, "ts": pd.date_range(start, periods=n, freq=freq), "value": values, "quality_flag": flags or ["ok"] * n})


def weather(n=48, station="W1") -> pd.DataFrame:
    return pd.DataFrame({"station_key": station, "ts": pd.date_range(T0, periods=n, freq="h"), "temp_c": np.linspace(-5.0, 3.0, n)})


def two_sensors() -> pd.DataFrame:
    a = samples([50.0 + (i % 7) * 7 for i in range(48)], "S1")
    b = samples([40.0 + (i % 5) * 15 for i in range(48)], "S2")
    b.loc[[5, 6], "quality_flag"] = ["suspect", "missing"]
    b.loc[7, "value"] = np.nan
    return pd.concat([a, b], ignore_index=True)


# ---------------------------------------------------------------------------------------------------------------------- the rules at their boundaries
@pytest.mark.parametrize("stamp,label", [("2025-10-31 23:59", None), ("2025-11-01 00:00", "2025/26"), ("2025-12-31 23:59", "2025/26"), ("2026-01-01 00:00", "2025/26"), ("2026-03-31 23:59", "2025/26"),
                                         ("2026-04-01 00:00", None), ("2026-11-01 00:00", "2026/27")])
def test_winter_label_changes_on_the_first_of_the_month_and_the_season_starts_in_july(stamp, label):
    assert grid.winter_label(pd.Timestamp(stamp), context=CTX) == label


def test_winter_label_of_a_series_keeps_the_index_and_gives_none_for_a_missing_time():
    ts = pd.Series(pd.to_datetime(["2025-12-01 00:00", None, "2026-06-01 00:00"]), index=["a", "b", "c"])
    out = grid.winter_label(ts, context=CTX)
    assert out.index.tolist() == ["a", "b", "c"] and out.tolist() == ["2025/26", None, None]
    assert grid.winter_label(pd.Series([], dtype="datetime64[ns]"), context=CTX).tolist() == []


@pytest.mark.parametrize("value,band_hit", [(100.0, False), (100.0001, True), (99.9999, False)])
def test_hours_above_counts_samples_strictly_above_the_band(value, band_hit):
    sensor = sensor_frame()
    z = grid.zone_load_percent(samples([50.0, value, 50.0]), sensor, context=CTX)
    row = grid.hours_above(z, sensor, bands=(100.0,), context=CTX).iloc[0]
    assert row["hours_above"] == (1.0 if band_hit else 0.0) and row["ok_samples"] == 3 and row["coverage"] == 1.0


def test_hours_above_leaves_out_suspect_samples_and_says_so_in_the_coverage():
    sensor = sensor_frame()
    z = grid.zone_load_percent(samples([110.0, 110.0, 110.0, 50.0], flags=["ok", "suspect", "ok", "ok"]), sensor, context=CTX)
    row = grid.hours_above(z, sensor, bands=(100.0,), context=CTX).iloc[0]
    assert (row["hours_above"], row["ok_samples"], row["rows"], row["coverage"]) == (2.0, 3, 4, 0.75)


def test_the_peak_is_the_first_sample_at_the_maximum_and_its_outdoor_temperature_is_the_one_at_that_time():
    sensor = sensor_frame()
    z = grid.zone_load_percent(samples([50.0, 80.0, 80.0, 70.0]), sensor, context=CTX)
    p = grid.peak_load(z, sensor, weather(4), context=CTX).iloc[0]
    assert p["peak_percent"] == 80.0 and p["peak_ts_utc"] == T0 + pd.Timedelta(hours=1) and p["outdoor_c"] == pytest.approx(weather(4).temp_c.iloc[1], abs=1e-4)


def test_a_peak_is_valid_at_exactly_the_completeness_limit_and_not_below():
    sensor = sensor_frame()
    nine_of_ten = grid.peak_load(grid.zone_load_percent(samples([50.0] * 10, flags=["ok"] * 9 + ["suspect"]), sensor, context=CTX), sensor, weather(10), context=CTX).iloc[0]
    eight_of_ten = grid.peak_load(grid.zone_load_percent(samples([50.0] * 10, flags=["ok"] * 8 + ["suspect"] * 2), sensor, context=CTX), sensor, weather(10), context=CTX).iloc[0]
    assert nine_of_ten["completeness"] == pytest.approx(0.9) and bool(nine_of_ten["valid"]) is True
    assert eight_of_ten["completeness"] == pytest.approx(0.8) and bool(eight_of_ten["valid"]) is False


def test_a_zone_with_no_valid_peak_has_no_rank_and_is_listed_after_the_ranked_ones():
    sensor = sensor_frame()
    m = pd.concat([samples([60.0] * 10, "S1"), samples([95.0] * 10, "S2", flags=["ok"] * 5 + ["suspect"] * 5)], ignore_index=True)
    ranked = grid.rank_zones(grid.peak_load(grid.zone_load_percent(m, sensor, context=CTX), sensor, weather(10), context=CTX), context=CTX)
    assert ranked["zone_key"].tolist() == ["ZONE-0001", "ZONE-0002"] and ranked["rank"].iloc[0] == 1.0 and np.isnan(ranked["rank"].iloc[1])


@pytest.mark.parametrize("values,expected", [([100.0, 100.0, 100.0, 50.0], 0), ([50.0, 101.0, 101.0, 50.0], 1), ([50.0, 101.0, 50.0, 50.0], 0)])
def test_an_alarm_needs_a_value_above_the_limit_for_at_least_the_minimum_duration(values, expected):
    out = grid.recompute_alarms(samples(values), sensor_frame().iloc[:1], context=CTX)
    assert len(out) == expected
    if expected:
        assert out["samples"].iloc[0] == 2 and out["raised_ts"].iloc[0] == T0 + pd.Timedelta(hours=1) and out["cleared_ts"].iloc[0] == T0 + pd.Timedelta(hours=3)


def test_a_series_that_ends_inside_an_alarm_has_no_cleared_time():
    out = grid.recompute_alarms(samples([50.0, 101.0, 101.0, 101.0]), sensor_frame().iloc[:1], context=CTX)
    assert len(out) == 1 and pd.isna(out["cleared_ts"].iloc[0]) and out["samples"].iloc[0] == 3


@pytest.mark.parametrize("quiet_hours,incidents", [(2, 1), (3, 1), (4, 2)])
def test_two_runs_merge_when_the_quiet_time_between_them_is_at_most_the_merge_gap(quiet_hours, incidents):
    values = [101.0, 101.0] + [50.0] * quiet_hours + [101.0, 101.0, 50.0]          # the first run clears at hour 2, the next one starts quiet_hours later
    out = grid.recompute_alarms(samples(values), sensor_frame().iloc[:1], context=CTX)
    assert len(out) == incidents


@pytest.mark.parametrize("gap_seconds,numbers", [(8 * 3600 - 1, [1, 1]), (8 * 3600, [1, 1]), (8 * 3600 + 1, [1, 2])])
def test_incident_groups_merge_at_exactly_the_gap_of_eight_hours(gap_seconds, numbers):
    raised = [T0, T0 + pd.Timedelta(seconds=gap_seconds)]
    a = pd.DataFrame({"net_key": "NET-1", "alarm_type": "x", "raised_ts": raised, "cleared_ts": [T0, raised[1]]})
    assert grid.incident_groups(a, context=CTX).tolist() == numbers


def test_incident_groups_never_merge_two_types_or_two_elements_and_number_in_the_order_of_net_type_time():
    t = pd.Timestamp
    a = pd.DataFrame({"net_key": ["NET-2", "NET-1", "NET-1", "NET-1"], "alarm_type": ["x", "y", "x", "x"],
                      "raised_ts": [t("2026-01-01 00:00"), t("2026-01-01 00:00"), t("2026-01-01 02:00"), t("2026-01-01 00:00")], "cleared_ts": [None, None, None, None]})
    assert grid.incident_groups(a, context=CTX).tolist() == [3, 2, 1, 1]          # NET-1 x (two alarms, a null cleared time counts as the raised time), NET-1 y, NET-2 x


def test_a_local_day_of_the_clock_change_has_23_or_25_hours():
    sensor = sensor_frame()
    for start, hours in (("2026-03-28 00:00", 23), ("2026-10-24 00:00", 25)):
        m = samples([1.0] * 96, start=start)
        b = grid.bucket_peak(m, sensor, "day", tz="Europe/Copenhagen", context=CTX)
        change_day = b[b["bucket"].dt.strftime("%m-%d") == ("03-29" if hours == 23 else "10-25")]
        assert change_day["ok_count"].iloc[0] == hours


def test_a_week_starts_on_monday_and_counts_only_the_samples_inside_it():
    b = grid.bucket_peak(samples([1.0] * 24 * 8), sensor_frame(), "week", context=CTX)       # Thursday 2026-01-01 to Thursday 2026-01-08
    assert b["bucket"].dt.day_name().unique().tolist() == ["Monday"] and b["ok_count"].tolist() == [96, 96]


def test_a_bucket_without_an_ok_sample_is_not_listed_and_a_suspect_spike_is_not_the_peak():
    m = samples([10.0] * 24 + [500.0] * 24, flags=["ok"] * 24 + ["suspect"] * 24)
    b = grid.bucket_peak(m, sensor_frame().iloc[:1], "day", context=CTX)
    assert len(b) == 1 and b["peak"].iloc[0] == 10.0


def test_completeness_counts_the_days_of_the_window_inclusive_and_a_sensor_without_rows_as_zero():
    sensor = sensor_frame()
    m = samples([1.0] * 24)
    one_day = grid.completeness(m, sensor.iloc[:1], "2026-01-01", "2026-01-01", context=CTX).iloc[0]
    two_days = grid.completeness(m, sensor.iloc[:1], "2026-01-01", "2026-01-02", context=CTX).iloc[0]
    none = grid.completeness(m.iloc[:0], sensor.iloc[:1], "2026-01-01", "2026-01-01", context=CTX).iloc[0]
    assert (one_day["expected"], one_day["share"], two_days["expected"], two_days["share"]) == (24, 1.0, 48, 0.5)
    assert (none["expected"], none["rows"], none["share"]) == (24, 0, 0.0) and np.isnan(none["share_of_present"])


def test_completeness_starts_at_the_install_date_when_it_is_inside_the_window():
    sensor = sensor_frame(install_date=dt.date(2026, 1, 2))
    got = grid.completeness(samples([1.0] * 24), sensor.iloc[:1], "2026-01-01", "2026-01-02", context=CTX).iloc[0]
    assert got["expected"] == 24


def test_the_load_duration_curve_ranks_the_ok_samples_highest_first_and_a_gap_shortens_it():
    sensor = sensor_frame()
    z = grid.zone_load_percent(samples([10.0, 30.0, 30.0, 20.0, 99.0], flags=["ok", "ok", "ok", "ok", "suspect"]), sensor.iloc[:1], context=CTX)
    c = grid.load_duration_curve(z, sensor.iloc[:1], context=CTX)
    assert c["load_percent"].tolist() == [30.0, 30.0, 20.0, 10.0] and c["hours"].tolist() == [1.0, 2.0, 3.0, 4.0]


def test_a_sample_with_a_null_value_is_never_zero_in_the_aggregates_of_the_day():
    d = grid.daily_from_raw(samples([10.0, np.nan, 30.0], flags=["ok", "missing", "ok"]), context=CTX).iloc[0]
    assert (d["min"], d["max"], d["avg"], d["count"]) == (10.0, 30.0, 20.0, 2) and d["availability_pct"] == pytest.approx(66.67, abs=0.01)


def test_a_null_value_flagged_ok_is_left_out_of_the_count_but_counts_as_available():
    """Documented rule, odd input: the aggregates take ok samples with a value, availability_pct takes the ok flags over the present slots. The release never has an ok flag without a value."""
    d = grid.daily_from_raw(samples([10.0, np.nan, 30.0]), context=CTX).iloc[0]
    assert d["count"] == 2 and d["availability_pct"] == 100.0


# ---------------------------------------------------------------------------------------------------------------------- four properties of every function
def frames() -> dict:
    return {"sensor": sensor_frame(), "m": two_sensors(), "wx": weather(), "alarm": pd.DataFrame({"net_key": ["NET-1", "NET-1", "NET-2"], "alarm_type": ["load_high"] * 3, "sensor_type": ["load_percent"] * 3,
            "zone_key": ["ZONE-0001", "ZONE-0001", "ZONE-0002"], "severity": ["warning"] * 3, "sns_key": ["S1", "S1", "S2"],
            "raised_ts": pd.to_datetime(["2026-01-01 03:00", "2026-01-01 06:00", "2026-01-02 00:00"]), "cleared_ts": pd.to_datetime(["2026-01-01 05:00", "2026-01-01 08:00", "2026-01-02 02:00"])})}


def zone(f):
    return grid.zone_load_percent(f["m"], f["sensor"], context=CTX)


CALLS = {
    "zone_load_percent": zone,
    "peak_load": lambda f: grid.peak_load(zone(f), f["sensor"], f["wx"], context=CTX),
    "rank_zones": lambda f: grid.rank_zones(grid.peak_load(zone(f), f["sensor"], f["wx"], context=CTX), context=CTX),
    "hours_above": lambda f: grid.hours_above(zone(f), f["sensor"], bands=(50.0,), context=CTX),
    "load_duration_curve": lambda f: grid.load_duration_curve(zone(f), f["sensor"], context=CTX),
    "recompute_alarms": lambda f: grid.recompute_alarms(f["m"], f["sensor"], context=CTX),
    "alarm_summary": lambda f: grid.alarm_summary(f["alarm"], context=CTX),
    "completeness": lambda f: grid.completeness(f["m"], f["sensor"], "2026-01-01", "2026-01-02", context=CTX),
    "daily_from_raw": lambda f: grid.daily_from_raw(f["m"], context=CTX),
    "valid_samples": lambda f: grid.valid_samples(f["m"], context=CTX),
    "bucket_peak": lambda f: grid.bucket_peak(f["m"], f["sensor"], "day", context=CTX),
}


def as_rows(r):
    """The result in a form that does not depend on the order of its rows (a named tuple is read field by field)."""
    if isinstance(r, tuple) and hasattr(r, "_fields"):
        return [as_rows(x) for x in r]
    if isinstance(r, pd.DataFrame):
        return r.sort_values(list(r.columns), kind="stable").reset_index(drop=True)
    return r


def same(a, b):
    if isinstance(a, list):
        return all(same(x, y) for x, y in zip(a, b)) and len(a) == len(b)
    if isinstance(a, pd.DataFrame):
        pd.testing.assert_frame_equal(a, b)
        return True
    return a == b


@pytest.mark.parametrize("name", sorted(CALLS))
def test_an_empty_frame_gives_an_empty_result_or_a_typed_error(name):
    f = {k: v.iloc[:0].copy() for k, v in frames().items()}
    try:
        r = CALLS[name](f)
    except HalvaroError:
        return
    parts = r if isinstance(r, tuple) else (r,)
    frames_ = [p for p in parts if isinstance(p, pd.DataFrame)]
    assert all(len(p) == 0 for p in frames_) or not frames_


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_order_of_the_rows_of_the_input_changes_nothing_but_the_order_of_the_rows_of_the_result(name):
    f = frames()
    shuffled = {k: v.sample(frac=1.0, random_state=3).reset_index(drop=True) for k, v in f.items()}
    assert same(as_rows(CALLS[name](f)), as_rows(CALLS[name](shuffled)))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_duplicated_row_is_a_typed_error_or_leaves_the_result_as_it_was(name):
    f = frames()
    base = CALLS[name](f)
    dup = {k: pd.concat([v, v.iloc[:1]], ignore_index=True) for k, v in f.items() if k in ("m", "sensor")} | {k: v for k, v in f.items() if k not in ("m", "sensor")}
    try:
        got = CALLS[name](dup)
    except HalvaroError:
        return
    assert same(as_rows(base), as_rows(got)) or name in ("daily_from_raw", "valid_samples", "alarm_summary", "bucket_peak", "completeness", "recompute_alarms")


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_input_frames_are_not_changed(name):
    f = frames()
    before = {k: v.copy(deep=True) for k, v in f.items()}
    CALLS[name](f)
    for k in f:
        pd.testing.assert_frame_equal(f[k], before[k])


# ---------------------------------------------------------------------------------------------------------------------- routes and ground (planar metres of the WKT)
def square(x0: float, x1: float) -> str:
    return f"POLYGON (({x0} -5, {x1} -5, {x1} 5, {x0} 5, {x0} -5))"


def routes(planned: float = 100.0, as_built: float = 100.6) -> pd.DataFrame:
    rows = [("P1", 1, "planned_route", "LINESTRING (0 0, 100 0)", planned), ("P1", 2, "as_built_route", f"LINESTRING (0 0, {as_built} 0)", as_built)]
    return pd.DataFrame(rows, columns=["prj_key", "version", "kind", "geom", "length_m"]).assign(valid_from=dt.date(2025, 1, 1), valid_to=None, area_m2=np.nan)


def ground(*parts) -> pd.DataFrame:
    return pd.DataFrame(parts, columns=["area_id", "soil_class", "groundwater", "bearing_capacity", "geom"]).assign(contamination_flag=False, surveyed_on=dt.date(2025, 1, 1), survey_kind="desk_study")


TWO = ground(("G1", "clay", "high", "poor", square(0, 60)), ("G2", "sand", "low", "good", square(60, 100)))


def test_the_metres_of_a_route_in_each_polygon_are_the_planar_length_of_the_crossing():
    got = grid.route_ground_intersection(routes(), TWO, context=CTX).set_index("soil_class")
    assert got["metres"].to_dict() == {"clay": 60.0, "sand": 40.0} and got["share_of_route"].to_dict() == {"clay": 0.6, "sand": 0.4}
    built = grid.route_ground_intersection(routes(), TWO, kind="as_built_route", context=CTX)
    assert built["kind"].unique().tolist() == ["as_built_route"]


def test_the_majority_soil_is_the_class_with_most_metres_and_a_tie_goes_to_the_class_that_sorts_first():
    assert grid.majority_soil(grid.route_ground_intersection(routes(), TWO, context=CTX), context=CTX)["soil_class"].tolist() == ["clay"]
    tie = ground(("G1", "sand", "high", "poor", square(0, 50)), ("G2", "clay", "low", "good", square(50, 100)))
    got = grid.majority_soil(grid.route_ground_intersection(routes(), tie, context=CTX), context=CTX)
    assert got["soil_class"].tolist() == ["clay"] and got["share"].tolist() == [0.5]


def test_a_polygon_that_only_touches_the_route_or_lies_far_away_is_no_crossing_and_gives_no_row():
    near = ground(("G1", "clay", "high", "poor", "POLYGON ((0 0.02, 100 0.02, 100 5, 0 5, 0 0.02))"))
    far = ground(("G1", "clay", "high", "poor", "POLYGON ((0 50, 100 50, 100 60, 0 60, 0 50))"))
    assert grid.route_ground_intersection(routes(), near, context=CTX).empty and grid.route_ground_intersection(routes(), far, context=CTX).empty


def test_a_route_through_poor_ground_and_high_groundwater_is_flagged_with_the_metres_and_the_share():
    got = grid.route_conditions_summary(grid.route_ground_intersection(routes(), TWO, context=CTX), context=CTX).iloc[0]
    assert (got["poor_bearing_m"], got["poor_bearing_share"], got["high_groundwater_m"]) == (60.0, 0.6, 60.0) and bool(got["crosses_poor_bearing"]) and bool(got["crosses_high_groundwater"])


@pytest.mark.parametrize("as_built,changed", [(100.4, False), (100.5, False), (100.6, True), (99.4, True)])
def test_a_route_has_changed_when_its_length_differs_by_more_than_half_a_metre(as_built, changed):
    got = grid.route_change(routes(100.0, as_built), context=CTX).iloc[0]
    assert bool(got["changed"]) is changed and got["delta_m"] == pytest.approx(as_built - 100.0)


def test_a_route_with_only_an_as_built_version_has_no_planned_length_and_has_not_changed():
    got = grid.route_change(routes()[lambda f: f["kind"] == "as_built_route"], context=CTX).iloc[0]
    assert pd.isna(got["planned_length_m"]) and pd.isna(got["delta_m"]) and bool(got["changed"]) is False


def test_a_planned_length_of_zero_gives_no_percent_and_two_planned_versions_are_refused():
    got = grid.route_change(routes(0.0, 5.0), context=CTX).iloc[0]
    assert pd.isna(got["delta_percent"])
    with pytest.raises(FrameError, match="more than one planned route version"):
        grid.route_change(pd.concat([routes(), routes().iloc[:1].assign(version=3)], ignore_index=True), context=CTX)


# ---------------------------------------------------------------------------------------------------------------------- unusable values are a typed error, not a pandas error
@pytest.mark.parametrize("call", [
    lambda m, s: grid.zone_load_percent(m, s, context=CTX), lambda m, s: grid.daily_from_raw(m, context=CTX), lambda m, s: grid.valid_samples(m, context=CTX),
    lambda m, s: grid.recompute_alarms(m, s, context=CTX), lambda m, s: grid.bucket_peak(m, s, "day", context=CTX)], ids=["zone_load_percent", "daily_from_raw", "valid_samples", "recompute_alarms", "bucket_peak"])
def test_a_sample_value_that_is_text_and_no_number_is_a_frame_error_that_names_the_column(call):
    m = samples([10.0, 20.0, 30.0]).astype({"value": object})
    m.loc[1, "value"] = "20x"
    with pytest.raises(FrameError, match=r"telemetry\.measurement\.value holds text that is not a number"):
        call(m, sensor_frame())


def test_a_sample_value_that_is_a_number_written_as_text_is_still_read_as_before():
    m = samples([10.0, 20.0, 30.0]).astype({"value": object})
    m.loc[1, "value"] = "20"
    assert len(grid.valid_samples(m, context=CTX)) == 3


def test_a_weather_observation_without_a_time_is_a_frame_error():
    w = weather(4)
    w.loc[1, "ts"] = pd.NaT
    with pytest.raises(FrameError, match=r"telemetry\.weather_observation\.ts"):
        grid.outdoor_at(w, pd.Series(pd.to_datetime(["2026-01-01 01:00"])), "W1", context=CTX)


@pytest.mark.parametrize("column", ["interval_s", "limit_high", "limit_low", "alarm_min_duration_s", "alarm_merge_gap_s"])
def test_a_sensor_column_of_text_is_a_frame_error_that_names_the_column(column):
    s = sensor_frame().astype({column: object})
    s[column] = ["900x", "900x"]
    with pytest.raises(FrameError, match=rf"telemetry\.sensor\.{column}"):
        grid.recompute_alarms(samples([50.0, 101.0, 101.0, 50.0]), s, context=CTX)


def test_a_route_share_without_a_version_is_a_frame_error_and_not_a_missing_column():
    shares = grid.route_ground_intersection(routes(), TWO, context=CTX)
    with pytest.raises(FrameError, match=r"null prj_key or version"):
        grid.route_conditions_summary(shares.assign(version=None), context=CTX)


@pytest.mark.parametrize("name", ["peak_load", "hours_above", "load_duration_curve"])
def test_a_sensor_of_the_series_that_is_not_in_the_sensor_table_is_a_frame_error_that_names_it(name):
    s = sensor_frame()
    z = grid.zone_load_percent(pd.concat([samples([50.0] * 5, "S1"), samples([60.0] * 5, "S2")], ignore_index=True), s, context=CTX)
    call = {"peak_load": lambda: grid.peak_load(z, s.iloc[:1], weather(5), context=CTX), "hours_above": lambda: grid.hours_above(z, s.iloc[:1], context=CTX),
            "load_duration_curve": lambda: grid.load_duration_curve(z, s.iloc[:1], context=CTX)}[name]
    with pytest.raises(FrameError, match=r"1 sensors of the series are not in telemetry\.sensor \(for example S2\)"):
        call()


# ---------------------------------------------------------------------------------------------------------------------- condition classes and repeat faults
def test_a_condition_class_starts_at_its_lower_bound_and_a_null_score_has_no_class():
    score = pd.Series([100.0, 80.0, 79.99, 60.0, 59.99, 40.0, 39.99, 20.0, 19.99, 0.0, np.nan])
    assert grid.condition_class_from_score(score, context=CTX).tolist() == ["A", "A", "B", "B", "C", "C", "D", "D", "E", "E", None]


@pytest.mark.parametrize("bad", [100.01, -0.01, np.inf])
def test_a_score_outside_zero_to_one_hundred_is_refused(bad):
    with pytest.raises(FrameError, match="score must be from 0 to 100"):
        grid.condition_class_from_score(pd.Series([50.0, bad]), context=CTX)


def faults() -> pd.DataFrame:
    t = pd.Timestamp
    return pd.DataFrame({"net_key": ["N1"] * 4 + ["N2"], "tkt_key": ["T1", "T2", "T3", "T4", "T5"], "repeat_of_tkt_key": [None, "T1", None, None, None],
                         "fault_ts": [t("2026-01-01 12:00"), t("2026-02-15 12:00"), t("2026-02-15 12:01"), t("2026-04-01 00:00"), t("2026-01-02 00:00")]})


def test_a_fault_is_a_repeat_when_the_same_element_had_one_at_most_the_gap_before_and_the_chain_counts_on():
    got = grid.repeat_faults(faults(), context=CTX).set_index("tkt_key")
    assert got["repeat"].to_dict() == {"T1": False, "T2": True, "T3": True, "T4": True, "T5": False}, "exactly 45 days is a repeat, another element is not"
    assert got["chain_length"].to_dict() == {"T1": 0, "T2": 1, "T3": 2, "T4": 3, "T5": 0} and got.loc["T2", "gap_days"] == 45.0
    assert got["previous_tkt_key"].dropna().to_dict() == {"T2": "T1", "T3": "T2", "T4": "T3"}


def test_a_fault_one_minute_past_the_gap_is_no_repeat_and_the_stored_link_is_compared_with_the_recomputed_one():
    f = faults().assign(fault_ts=pd.to_datetime(["2026-01-01 12:00", "2026-02-15 12:01", "2026-02-15 12:02", "2026-04-01 00:00", "2026-01-02 00:00"]))
    got = grid.repeat_faults(f, context=CTX).set_index("tkt_key")
    assert bool(got.loc["T2", "repeat"]) is False and bool(got.loc["T2", "agrees"]) is False, "stored as a repeat of T1, the times say it is not"
    assert bool(grid.repeat_faults(faults(), context=CTX).set_index("tkt_key").loc["T2", "agrees"]) is True
    assert not grid.repeat_faults(faults(), gap_days=0, context=CTX)["repeat"].any()


def test_the_order_of_the_fault_rows_does_not_change_the_repeats():
    a = grid.repeat_faults(faults(), context=CTX)
    b = grid.repeat_faults(faults().iloc[::-1].reset_index(drop=True), context=CTX)
    pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))
