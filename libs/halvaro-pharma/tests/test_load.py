"""The loaders on the recorded answers of the API: typed frames, provenance markers, q and filters, empty results, the row cap and the foreign keys between the frames."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest
from recorded import RecordedApi

from halvaro.core import FrameError
from halvaro.core.errors import ApiTruncated
from halvaro.pharma import ENTITIES, PharmaApi, load
from halvaro.pharma.columns import COLUMNS


@pytest.fixture()
def api() -> PharmaApi:
    return PharmaApi(RecordedApi())


def test_every_entity_has_a_loader_and_columns() -> None:
    assert set(load.LOADERS) == set(ENTITIES) == set(COLUMNS)
    assert all(COLUMNS[name][0][0] == e.key_column for name, e in ENTITIES.items())


def test_a_small_table_loads_whole_and_typed(api: PharmaApi) -> None:
    frame = load.substances(api)
    assert len(frame) == 90 and frame["sub_key"].is_unique
    assert list(frame.columns[:6]) == [n for n, _ in COLUMNS["substance"]]
    assert isinstance(frame["valid_from"].iloc[0], dt.date)
    assert frame["valid_to"].isna().all() or all(v is None or isinstance(v, dt.date) for v in frame["valid_to"])


def test_numbers_are_numbers_and_dates_are_dates(api: PharmaApi) -> None:
    cases = load.cases(api)
    assert len(cases) == 9
    assert pd.api.types.is_numeric_dtype(cases["extra_cost"]) and pd.api.types.is_numeric_dtype(cases["customers_ran_out"])
    assert all(isinstance(v, dt.date) for v in cases["opened_on"])
    assert all(v is None or isinstance(v, dt.date) for v in cases["closed_on"])


def test_provenance_in_attrs_and_columns(api: PharmaApi) -> None:
    frame = load.sites(api)
    prov = frame.attrs["provenance"]
    assert prov["source"] == "halvaro-pharma-api:/sites" and prov["transform"] == "halvaro.pharma.load.sites"
    assert prov["version"].startswith("pharma-api 0.5.0") and prov["rows"] == len(frame) == 41 and prov["data_date"] == "2026-11-30"
    assert (frame["_source"] == prov["source"]).all() and (frame["_transform"] == prov["transform"]).all() and (frame["_version"] == prov["version"]).all()


def test_markers_can_be_left_out_but_attrs_stay(api: PharmaApi) -> None:
    frame = load.sites(api, markers=False)
    assert not set(load.MARKERS) & set(frame.columns) and "provenance" in frame.attrs


def test_the_marker_columns_survive_a_merge(api: PharmaApi) -> None:
    merged = load.sites(api).merge(load.substances(api), how="cross", suffixes=("", "_sub"))
    assert {"_source", "_source_sub"} <= set(merged.columns)


def test_q_searches_a_substring(api: PharmaApi) -> None:
    frame = load.items(api, q="qorvel", limit=5)
    assert len(frame) == 1 and "Qorvelta" in frame["description"].iloc[0]
    assert frame.attrs["provenance"]["query"] == {"q": "qorvel"}


def test_a_filter_is_passed_as_the_api_writes_it(api: PharmaApi) -> None:
    frame = load.cases(api, case_type="recall", limit=5)
    assert len(frame) == 3 and set(frame["case_type"]) == {"recall"}
    assert frame.attrs["provenance"]["query"] == {"case_type": "recall"}
    open_cases = load.cases(api, closed_on="isnull:true", limit=3)
    assert open_cases["closed_on"].isna().all()


def test_an_empty_result_keeps_its_columns_and_provenance(api: PharmaApi) -> None:
    frame = load.items(api, q="zzzzzz", limit=5)
    assert frame.empty and list(frame.columns[: len(COLUMNS["item"])]) == [n for n, _ in COLUMNS["item"]]
    assert frame.attrs["provenance"]["rows"] == 0


def test_a_bad_as_of_is_refused_before_a_call(api: PharmaApi) -> None:
    with pytest.raises(FrameError, match="not a real calendar day"):
        load.items(api, as_of="2026-13-45")
    assert api._client.calls == []


def test_more_rows_than_max_rows_is_truncated_never_shorter(api: PharmaApi) -> None:
    with pytest.raises(ApiTruncated) as err:
        load.items(api, limit=5, max_rows=10)
    assert "narrow it" in str(err.value)
    with pytest.raises(ValueError):
        load.items(api, max_rows=0)


def test_an_unknown_entity_is_refused_before_a_call(api: PharmaApi) -> None:
    with pytest.raises(FrameError, match="not a record kind"):
        load.table(api, "person")
    assert api._client.calls == []


def test_foreign_keys_between_the_frames_resolve(api: PharmaApi) -> None:
    substances, sites, cases = load.substances(api), load.sites(api), load.cases(api)
    assert not cases["itm_key"].isna().any()
    assert set(load.items(api, q="qorvel", limit=5)["sub_key"]) <= set(substances["sub_key"])
    assert sites["sit_key"].is_unique and sites["pty_key"].notna().all()


def test_no_restricted_column_is_a_column_of_any_loader() -> None:
    names = {n for cols in COLUMNS.values() for n, _ in cols}
    assert not names & {"base_salary", "birth_date", "salary", "iban"}
