"""Each frame argument of the frame functions of halvaro-core replaced one at a time by an empty frame of text columns, one row, the rows doubled, a null first key and a column of nulls: the function answers or
raises an error of halvaro.core, never a raw pandas or numpy error. Synthetic frames."""
import datetime as dt

import halvaro.core as c
import pandas as pd
import pytest
from halvaro.core import HalvaroError

D, T = dt.date, pd.Timestamp
DATA = {
    "terms": pd.DataFrame({"k": ["a", "a", "b"], "valid_from": [D(2025, 1, 1), D(2026, 1, 1), D(2025, 1, 1)], "valid_to": [D(2025, 12, 31), None, None], "v": [1, 2, 3]}),
    "left": pd.DataFrame({"k": ["a", "b", "c"], "d": [D(2025, 6, 1), D(2026, 6, 1), D(2026, 1, 1)]}),
    "pts": pd.DataFrame({"ts": [T("2026-01-01"), T("2026-01-02")], "k": ["a", "a"], "v": [1, 2]}),
    "iv": pd.DataFrame({"from_ts": [T("2026-01-01")], "to_ts": [T("2026-01-03")], "k": ["a"], "w": ["x"]}),
    "money": pd.DataFrame({"currency": ["DKK", "DKK"], "amount": [1.0, 2.0], "g": ["x", "y"]}),
    "chunk": pd.DataFrame({"k": ["a", "b"], "v": [1.0, 2.0]}),
    "keys": pd.DataFrame({"emp_key": ["EMP-000001", "EMP-000002"]}),
    "agg": pd.DataFrame({"dep": ["a", "b"], "base_salary": [1.0, 2.0], "n": [10, 10]}),
}
CASES = {
    "rows_on": (["terms"], lambda a: c.rows_on(a["terms"], D(2026, 6, 1), key="k")),
    "asof_join": (["left", "terms"], lambda a: c.asof_join(a["left"], a["terms"], "d", "k")),
    "check_contiguity": (["terms"], lambda a: c.check_contiguity(a["terms"], key="k")),
    "interval_join": (["pts", "iv"], lambda a: c.interval_join(a["pts"], a["iv"], key="k")),
    "join_report": (["left", "terms"], lambda a: c.join_report(a["left"], a["terms"], "k")),
    "guarded_sum": (["money"], lambda a: c.guarded_sum(a["money"], "amount", by="g")),
    "reduce_chunks": (["chunk"], lambda a: c.reduce_chunks([a["chunk"]], "k", {"s": ("v", "sum")})),
    "check_key_column": (["keys"], lambda a: c.check_key_column(a["keys"], "emp_key")),
    "require_frame_columns": (["keys"], lambda a: c.require_frame_columns(a["keys"], "hr.employee", ["emp_key"])),
    "assert_aggregate": (["agg"], lambda a: c.assert_aggregate(a["agg"], "base_salary", ["dep"], 8, count_column="n")),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_an_empty_one_row_doubled_or_null_frame_is_answered_or_refused_in_the_words_of_the_library(name):
    params, call = CASES[name]
    base = {p: DATA[p] for p in params}
    call(base)
    for p in params:
        frame = base[p]
        first = frame.columns[0]
        variants = {"empty": pd.DataFrame({x: pd.Series([], dtype=object) for x in frame.columns}), "one_row": frame.head(1), "doubled": pd.concat([frame, frame], ignore_index=True),
                    "null_first": frame.assign(**{first: [None, *frame[first].tolist()[1:]]}), "all_null": frame.assign(**{first: [None] * len(frame)})}
        for variant, changed in variants.items():
            try:
                call({**base, p: changed})
            except HalvaroError:
                pass
            except Exception as e:      # noqa: BLE001  a raw error is a defect
                pytest.fail(f"{name} with {p} as {variant}: raw {type(e).__name__}: {str(e)[:100]}")
