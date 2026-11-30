"""Differential tests of the frame functions of halvaro-core: each function over seeded random frames against a plain loop written the slow way (a row by row filter, a day by day count). Seeded, so a failure repeats;
the inputs have gaps, overlaps, open ends, unknown keys, empty frames, unsorted rows and nulls in the keys."""
import datetime as dt
import itertools
import random

import pandas as pd

from halvaro.core import (
    asof_join,
    check_contiguity,
    is_working_day,
    net_working_days,
    reduce_chunks,
)

D = dt.date


def day(rng, start=None, span=120):
    return (start or D(2025, 1, 1)) + dt.timedelta(days=rng.randint(0, span))


def test_asof_join_equals_a_row_by_row_search_for_random_effective_dated_tables():
    rng = random.Random(11)
    for trial in range(200):
        rows = []
        for k in "abc":
            cur = day(rng, span=30)
            for _ in range(rng.randint(0, 4)):
                end, open_ = cur + dt.timedelta(days=rng.randint(0, 40)), rng.random() < 0.15
                rows.append({"k": k, "valid_from": cur, "valid_to": None if open_ else end, "v": len(rows)})
                if open_:
                    break
                cur = end + dt.timedelta(days=1 + (rng.random() < 0.3) * rng.randint(0, 5))
        right = pd.DataFrame(rows, columns=["k", "valid_from", "valid_to", "v"]).sample(frac=1, random_state=trial).reset_index(drop=True)
        left = pd.DataFrame({"k": [rng.choice(["a", "b", "c", "z"]) for _ in range(15)], "d": [day(rng, D(2024, 12, 20), 200) for _ in range(15)]})
        got = asof_join(left, right, "d", "k")
        assert len(got) == len(left)
        for i, r in left.iterrows():
            hit = right[(right["k"] == r["k"]) & (right["valid_from"] <= r["d"]) & (right["valid_to"].isna() | (right["valid_to"] >= r["d"]))]
            if hit.empty:
                assert pd.isna(got.loc[i, "v"]), (trial, r.to_dict())
            else:
                assert got.loc[i, "v"] == hit["v"].iloc[0], (trial, r.to_dict())


def test_reduce_chunks_equals_the_grouped_aggregation_of_the_whole_frame_for_random_cuts():
    rng = random.Random(12)
    for trial in range(150):
        n = rng.randint(0, 60)
        df = pd.DataFrame({"k": [rng.choice(["a", "b", "c", None]) for _ in range(n)], "v": [rng.choice([1.5, 2.0, -3.25, 0.0]) for _ in range(n)], "w": [rng.randint(-5, 5) for _ in range(n)]})
        cuts = sorted({rng.randint(0, n) for _ in range(3)} | {0, n})
        chunks = [df.iloc[a:b] for a, b in itertools.pairwise(cuts)] or [df]
        got = reduce_chunks(chunks, "k", {"s": ("v", "sum"), "cnt": ("w", "count"), "mn": ("w", "min"), "mx": ("w", "max")})
        want = df.groupby("k", dropna=False).agg(s=("v", "sum"), cnt=("w", "count"), mn=("w", "min"), mx=("w", "max")).reset_index()
        pd.testing.assert_frame_equal(got.sort_values("k", na_position="last").reset_index(drop=True), want.sort_values("k", na_position="last").reset_index(drop=True), check_dtype=False, obj=f"trial {trial}")


def test_check_contiguity_finds_exactly_the_gaps_and_overlaps_that_a_sorted_pairwise_walk_finds():
    rng = random.Random(13)
    for trial in range(200):
        rows = []
        for k in "ab":
            cur = day(rng, span=20)
            for _ in range(rng.randint(1, 4)):
                end = cur + dt.timedelta(days=rng.randint(0, 30))
                rows.append({"k": k, "valid_from": cur, "valid_to": end})
                cur = end + dt.timedelta(days=rng.choice([-3, 0, 1, 1, 1, 2, 5]))
        f = pd.DataFrame(rows).sample(frac=1, random_state=trial)
        want = sum(1 for _, g in f.sort_values(["k", "valid_from"]).groupby("k") for a, b in zip(g["valid_to"].iloc[:-1], g["valid_from"].iloc[1:]) if b != a + dt.timedelta(days=1))
        assert len(check_contiguity(f, key="k")) == want, trial


def test_net_working_days_equals_a_day_by_day_count_for_random_people_regions_and_leave():
    rng = random.Random(14)
    for trial in range(40):
        persons = pd.DataFrame({"emp_key": [f"E{i}" for i in range(5)], "region": [rng.choice(["DK", "DE-HH", "DE-NI"]) for _ in range(5)]})
        leave = pd.DataFrame([{"emp_key": f"E{rng.randint(0, 4)}", "start": (s := day(rng, span=300)), "end": s + dt.timedelta(days=rng.randint(0, 20))} for _ in range(rng.randint(0, 12))], columns=["emp_key", "start", "end"])
        first = day(rng, span=100)
        last = first + dt.timedelta(days=rng.randint(0, 120))
        got = net_working_days(persons, leave, first, last).set_index("emp_key")
        for person, region in persons.itertuples(index=False):
            working = [d for d in (first + dt.timedelta(days=i) for i in range((last - first).days + 1)) if is_working_day(d, region)]
            covered = {s + dt.timedelta(days=i) for s, e in zip(leave[leave["emp_key"] == person]["start"], leave[leave["emp_key"] == person]["end"]) for i in range((e - s).days + 1)}
            assert (got.loc[person, "working_days"], got.loc[person, "leave_days"]) == (len(working), len([d for d in working if d in covered])), (trial, person)


def test_join_report_counts_and_rows_follow_the_sql_rule_that_a_null_key_never_matches():
    from halvaro.core import join_report
    rng = random.Random(3)
    for trial in range(300):
        pool = [f"EMP-{i:06d}" for i in range(1, 8)] + [None]
        left = pd.DataFrame({"k": pd.Series([rng.choice(pool) for _ in range(rng.randint(0, 12))], dtype=object)})
        right = pd.DataFrame({"k": pd.Series([rng.choice([*pool, "EMP-000099"]) for _ in range(rng.randint(0, 12))], dtype=object)})
        left["x"], right["y"] = range(len(left)), range(len(right))
        ln, rn = left[left["k"].notna()], right[right["k"].notna()]
        lonly, ronly = ln[~ln["k"].isin(rn["k"])], rn[~rn["k"].isin(ln["k"])]
        matched = len(ln.merge(rn, on="k", how="inner"))
        rows = {"left": matched + len(left) - len(ln) + len(lonly), "inner": matched, "right": matched + len(right) - len(rn) + len(ronly), "outer": matched + len(left) - len(ln) + len(lonly) + len(right) - len(rn) + len(ronly)}
        for how, n in rows.items():
            got = join_report(left, right, "k", how=how)
            assert len(got.frame) == n, (trial, how)
            counts = got.report.counts
            assert counts["left_only_rows"] == len(lonly) + left["k"].isna().sum() and counts["right_only_rows"] == len(ronly) + right["k"].isna().sum(), (trial, how)
            assert counts["left_only_keys"] == lonly["k"].nunique() + int(left["k"].isna().any()) and counts["right_only_keys"] == ronly["k"].nunique() + int(right["k"].isna().any()), (trial, how)


def test_format_number_equals_exact_decimal_rounding_half_up_with_thousand_separators_and_no_negative_zero():
    from decimal import ROUND_HALF_UP, Decimal

    from halvaro.core import format_number
    rng = random.Random(9)
    for _ in range(2000):
        x, d = round(rng.uniform(-2e7, 2e7), rng.choice([0, 1, 2, 3, 4])), rng.choice([0, 1, 2, 3])
        want = format(Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP), f",.{d}f")
        assert format_number(x, d) == (want[1:] if want.lstrip("-").replace(",", "").strip("0.") == "" else want), (x, d)


def test_a_round_trip_through_another_currency_loses_less_than_half_a_cent_of_the_smaller_unit_rounded_up():
    from halvaro.core import convert
    rng = random.Random(10)
    for _ in range(500):
        cents = rng.randint(-10**9, 10**9)
        back = int(convert(int(convert(cents, "DKK", "EUR", basis="booking")), "EUR", "DKK", basis="booking"))
        assert abs(back - cents) <= 4, cents
        back = int(convert(int(convert(cents, "DKK", "SEK", basis="booking")), "SEK", "DKK", basis="booking"))
        assert abs(back - cents) <= 10, cents
