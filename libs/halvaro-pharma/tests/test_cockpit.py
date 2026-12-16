"""The cockpit view helpers on the recorded answers: frames, counts as the answers state them, as-of choices, the trace of a value, and no restricted column."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest
from recorded import RecordedApi

from halvaro.core import FrameError
from halvaro.pharma import PharmaApi, cockpit

D1, D2 = "2026-11-09", "2026-11-30"


@pytest.fixture()
def api() -> PharmaApi:
    return PharmaApi(RecordedApi())


def test_screens_name_a_known_operation_once() -> None:
    assert len({s.key for s in cockpit.SCREENS}) == len(cockpit.SCREENS) == len(cockpit.BY_KEY)
    assert len({s.path for s in cockpit.SCREENS}) == len(cockpit.SCREENS)
    ops = {m for m in dir(PharmaApi) if not m.startswith("_")}
    for s in cockpit.SCREENS:
        snake = "".join("_" + c.lower() if c.isupper() else c for c in s.operation[3:]).lstrip("_")
        assert snake in ops, (s.key, snake)
        assert s.question.endswith("?")


def test_as_of_of_never_raises_and_never_passes_the_data_date() -> None:
    assert cockpit.as_of_of("2026-11-09", D2) == dt.date(2026, 11, 9)
    assert cockpit.as_of_of("2026-12-24", D2) == dt.date(2026, 11, 30)
    assert cockpit.as_of_of("nonsense", D2) == dt.date(2026, 11, 30)
    assert cockpit.as_of_of(None, D2, default="2026-11-09") == dt.date(2026, 11, 9)
    with pytest.raises(FrameError):
        cockpit.as_of_of("2026-11-09", "2026-13-01")


def test_as_of_choices_are_latest_first_with_the_data_date_marked() -> None:
    choices = cockpit.as_of_choices(D2, months=3, extra=[D1])
    days = [d for d, _ in choices]
    assert days == ["2026-11-30", "2026-11-09", "2026-10-31", "2026-09-30", "2026-08-31"]
    assert choices[0][1].endswith("(data date)") and len(set(days)) == len(days)
    assert cockpit.as_of_choices("2026-01-15", months=1)[1][0] == "2025-12-31"
    assert cockpit.as_of_choices(D2, months=1, extra=[D2])[0][0] == D2 and len(cockpit.as_of_choices(D2, months=1, extra=[D2])) == 2


def test_context_line_names_the_screen_and_the_day() -> None:
    assert "Cover screen" in cockpit.context_line("cover", D1) and "2026-11-09" in cockpit.context_line("cover", D1)
    assert cockpit.context_line("nowhere", D1).startswith("(Asked on the cockpit")


def test_customers_running_out_match_the_answers_own_count(api: PharmaApi) -> None:
    answer = api.cover_projection(D1, "PHITM-000001", customers="running_out")
    frame = cockpit.customers_running_out(answer)
    assert len(frame) == cockpit.headline(answer)["n_customers_running_out"] == answer.body["totals"]["customers_listed"]
    assert frame["runs_out_day"].is_monotonic_increasing and frame["cus_key"].is_unique
    assert frame["runs_out_on"].map(lambda v: dt.date.fromisoformat(v)).max() <= dt.date.fromisoformat(D1) + dt.timedelta(days=30)


def test_the_case_dossier_of_a_closed_shortage_lists_its_customers_whole(api: PharmaApi) -> None:
    answer = api.case_dossier(D1, "PHCAS-000002", top=3)
    frame = cockpit.customers_running_out(answer)
    assert len(frame) == frame.attrs["shown"] == frame.attrs["total"] == answer.body["shortage"]["n_customers_running_out"] == 1


def test_a_cut_list_says_how_much_was_cut(api: PharmaApi) -> None:
    answer = api.customer_exposure(D1, "PHCUS-000044", top=3)
    frame = cockpit.exposure(answer)
    assert len(frame) == frame.attrs["shown"] == 3 and frame.attrs["total"] == answer.body["totals"]["n_items"] > 3


def test_cover_by_warehouse_reads_both_shapes(api: PharmaApi) -> None:
    a = cockpit.cover_by_warehouse(api.cover_projection(D1, "PHITM-000001", customers="none"))
    b = cockpit.cover_by_warehouse(api.item_profile(D1, "PHITM-000002", top=3))
    assert {"wh_key", "on_hand", "runs_out_on"} <= set(a.columns) and set(a["wh_key"]) == set(b["wh_key"])


def test_running_out_by_warehouse_adds_up_to_the_headline(api: PharmaApi) -> None:
    for answer in (api.cover_projection(D1, "PHITM-000001", customers="none"), api.item_profile(D1, "PHITM-000002", top=3), api.case_dossier(D1, "PHCAS-000002", top=3)):
        frame = cockpit.running_out_by_warehouse(answer)
        assert not frame.empty and frame["n_customers_running_out"].sum() == cockpit.headline(answer)["n_customers_running_out"]


def test_signals_newest_first_and_marked_fictional(api: PharmaApi) -> None:
    answer = api.supply_signals(D1, "PHITM-000002")
    frame = cockpit.signals(answer)
    assert frame["fictional"].all() and frame["signal_date"].is_monotonic_decreasing
    assert not cockpit.score_components(answer).empty
    pushed_and_short = cockpit.internal_warnings(api.supply_signals(D2, "PHITM-000030"))
    unconfirmed = cockpit.internal_warnings(api.supply_signals(D1, "PHITM-000016"))
    assert list(pushed_and_short.columns[:3]) == ["kind", "po_key", "line_no"]
    assert set(pushed_and_short["kind"]) == {"pushed_date", "short_delivery"} and set(unconfirmed["kind"]) == {"unconfirmed_line"}


def test_internal_warnings_of_an_empty_answer_keep_their_columns(api: PharmaApi) -> None:
    class Empty:
        body = {"pushed_dates": [], "short_deliveries": [], "unconfirmed_lines": []}
        operation = "x"
        as_of = None
    out = cockpit.internal_warnings(Empty())  # type: ignore[arg-type]
    assert out.empty and list(out.columns) == ["kind", "po_key", "line_no"]


def test_case_options_and_recall_steps(api: PharmaApi) -> None:
    options = cockpit.case_options(api.case_log(D2, "PHCAS-000002"))
    assert {"option_no", "action_type", "decision", "cost"} <= set(options.columns) and options["option_no"].is_unique
    steps = cockpit.recall_steps(api.batch_trace(D2, rcl_key="PHRCL-000003"))
    assert {"rcl_key", "level", "status", "action_type"} <= set(steps.columns) and set(steps["rcl_key"]) == {"PHRCL-000003"}
    assert list(steps["status"]) == sorted(steps["status"])


def test_batch_customers_and_exposure_parts(api: PharmaApi) -> None:
    trace = api.batch_trace(D2, rcl_key="PHRCL-000003")
    assert not cockpit.batch_customers(trace).empty
    answer = api.customer_exposure(D1, "PHCUS-000044", top=3)
    for part in ("received", "open_cases", "recalled_batches"):
        assert not cockpit.exposure(answer, part).empty
    with pytest.raises(ValueError, match="part must be"):
        cockpit.exposure(answer, "everything")


def test_supplier_frames(api: PharmaApi) -> None:
    answer = api.supplier_profile(D1, "PHPTY-000002", top=3)
    assert len(cockpit.supplier_items(answer)) == 3 and len(cockpit.supplier_sites(answer)) == 1
    assert cockpit.dependency(api.supply_dependency(D1, sit_key="PHSIT-000005"))["share"].between(0, 1).all()


def test_a_missing_field_names_the_fields_there_are(api: PharmaApi) -> None:
    with pytest.raises(KeyError, match="no field 'nosuch'"):
        cockpit.rows(api.case_log(D1, "PHCAS-000002"), "nosuch")


def test_trace_carries_source_operation_field_and_data_date(api: PharmaApi) -> None:
    answer = api.supply_signals(D1, "PHITM-000002")
    t = cockpit.trace(answer, "score.total", table="pharma_core.external_signal")
    assert t["operation"] == "getSupplySignals" and t["field"] == "score.total" and t["app_url"] == "halvaro-pharma-api"
    assert t["data_date"] == "2026-11-30" and t["kind"] == "governed_number" and "PH.PRC.001" in t["summary"]
    assert "external_signal" in cockpit.trace_tables(answer)
    assert "field" not in cockpit.trace(answer)


def test_no_frame_holds_a_restricted_column(api: PharmaApi) -> None:
    answers = [api.item_profile(D1, "PHITM-000002", top=3), api.supply_signals(D1, "PHITM-000002"), api.case_dossier(D2, "PHCAS-000002", top=3), api.customer_exposure(D1, "PHCUS-000044", top=3)]
    frames: list[pd.DataFrame] = [cockpit.cover_by_warehouse(answers[0]), cockpit.signals(answers[1]), cockpit.case_options(answers[2]), cockpit.exposure(answers[3])]
    assert not {c for f in frames for c in f.columns} & {"base_salary", "birth_date", "salary", "iban"}


def test_the_columns_table_of_the_notes_is_true(api: PharmaApi) -> None:
    """notes/cockpit-frames.md lists the columns of every frame; they are the columns of the frames built from the recorded answers."""
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "notes" / "cockpit-frames.md").read_text(encoding="utf-8")
    table = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| `") and len(cells) == 3:
            table[cells[0].strip("`")] = [c.strip() for c in cells[2].split(",")]
    cover = api.cover_projection(D1, "PHITM-000001", customers="running_out")
    sig = api.supply_signals(D1, "PHITM-000002")
    warn = api.supply_signals(D2, "PHITM-000030")
    dossier = api.case_dossier(D1, "PHCAS-000002", top=3)
    trace = api.batch_trace(D2, rcl_key="PHRCL-000003")
    exposure = api.customer_exposure(D1, "PHCUS-000044", top=3)
    supplier = api.supplier_profile(D1, "PHPTY-000002", top=3)
    frames = {"dependency": cockpit.dependency(api.supply_dependency(D1, sit_key="PHSIT-000005")), "cover_by_warehouse": cockpit.cover_by_warehouse(cover),
              "customers_running_out": cockpit.customers_running_out(cover), "running_out_by_warehouse": cockpit.running_out_by_warehouse(cover), "signals": cockpit.signals(sig),
              "score_components": cockpit.score_components(sig), "internal_warnings": cockpit.internal_warnings(warn), "case_options": cockpit.case_options(dossier),
              "recall_steps": cockpit.recall_steps(trace), "batch_customers": cockpit.batch_customers(trace), 'exposure(answer, "received")': cockpit.exposure(exposure),
              'exposure(answer, "open_cases")': cockpit.exposure(exposure, "open_cases"), 'exposure(answer, "recalled_batches")': cockpit.exposure(exposure, "recalled_batches"),
              "supplier_items": cockpit.supplier_items(supplier), "supplier_sites": cockpit.supplier_sites(supplier)}
    assert set(table) == set(frames)
    for name, frame in frames.items():
        assert set(frame.columns) == set(table[name]), (name, sorted(set(frame.columns) ^ set(table[name])))


def test_signals_reads_an_item_profile_too(api: PharmaApi) -> None:
    frame = cockpit.signals(api.item_profile(D1, "PHITM-000002", top=3))
    assert not frame.empty and "sig_key" in frame.columns and frame.attrs["field"] == "signals.external"


def test_a_loader_loads_the_whole_suppliers_list_offline(api: PharmaApi) -> None:
    from halvaro.pharma import load
    frame = load.suppliers(api)
    assert len(frame) == 36 and frame["pty_key"].is_unique
