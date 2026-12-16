"""The client of the pharma API on recorded answers: every operation, every table call, the checks before a call and the errors of the API."""
from __future__ import annotations

import datetime as dt

import pytest
from recorded import CALLS, RecordedApi, RecordedTransport, canonical, recorded

from halvaro.core.errors import ApiBadRequest, ApiNotFound, ApiRefused, ApiTruncated, ApiUnavailable, RestrictedColumnRefusal
from halvaro.core.estate import EstateClient, StaticToken
from halvaro.pharma import Answer, Page, PharmaApi
from halvaro.pharma.client import _problem

D1, D2 = "2026-11-09", "2026-11-30"
OPERATIONS = [
    ("supply_dependency", dict(as_of=D1, sit_key="PHSIT-000005"), "getSupplyDependency"),
    ("supply_dependency", dict(as_of=D1, sub_key="PHSUB-000001"), "getSupplyDependency"),
    ("supply_signals", dict(as_of=D1, itm_key="PHITM-000002"), "getSupplySignals"),
    ("cover_projection", dict(as_of=D1, itm_key="PHITM-000001", customers="none"), "getCoverProjection"),
    ("cover_projection", dict(as_of=D1, itm_key="PHITM-000001", customers="none", gap_days=7), "getCoverProjection"),
    ("case_log", dict(as_of=D2, cas_key="PHCAS-000002"), "getCaseLog"),
    ("batch_trace", dict(as_of=D2, rcl_key="PHRCL-000003"), "getBatchTrace"),
    ("item_profile", dict(as_of=D1, itm_key="PHITM-000002", top=3), "getItemProfile"),
    ("supplier_profile", dict(as_of=D1, pty_key="PHPTY-000002", top=3), "getSupplierProfile"),
    ("case_dossier", dict(as_of=D1, cas_key="PHCAS-000002", top=3), "getCaseDossier"),
    ("batch_dossier", dict(as_of=D2, rcl_key="PHRCL-000003", top=3), "getBatchDossier"),
    ("customer_exposure", dict(as_of=D1, cus_key="PHCUS-000044", top=3), "getCustomerExposure"),
]


@pytest.mark.parametrize(("method", "args", "operation"), OPERATIONS, ids=[f"{m}-{i}" for i, (m, _, _) in enumerate(OPERATIONS)])
def test_every_operation_returns_an_answer_with_its_provenance(method, args, operation):
    api = PharmaApi(RecordedApi())
    answer = getattr(api, method)(**args)
    assert isinstance(answer, Answer) and answer.operation == operation
    assert answer.as_of == args["as_of"] and answer.data_date == "2026-11-30" == api.data_date
    prov = answer.provenance
    assert prov is not None and prov.source_tables and prov.as_of == answer.as_of and prov.data_contract.startswith("urn:halvaro:contract:pharma-core")
    assert prov.procedure_rule_id is None or prov.procedure_rule_id in prov.procedure_rule_ids


def test_a_rule_id_is_carried_where_a_rule_applies():
    api = PharmaApi(RecordedApi())
    assert api.supply_signals(D1, "PHITM-000002").rule_id == "PH.PRC.001"
    assert api.case_dossier(D2, "PHCAS-000009", top=3).rule_id == "PH.PRC.002"
    dep = api.supply_dependency(D1, sit_key="PHSIT-000005")
    assert dep.rule_id == recorded("/supply-dependency", as_of=D1, sit_key="PHSIT-000005")["body"]["provenance"]["procedure_rule_id"] and dep.rule_id


def test_the_client_sends_what_the_recording_holds_and_nothing_else():
    fake = RecordedApi()
    api = PharmaApi(fake)
    api.item_profile(dt.date(2026, 11, 9), "PHITM-000002", top=3)
    api.cover_projection(D1, "PHITM-000001", gap_days=7, customers="none")
    assert fake.calls == [canonical("/item-profile", {"as_of": D1, "itm_key": "PHITM-000002", "top": 3}),
                          canonical("/cover-projection", {"as_of": D1, "itm_key": "PHITM-000001", "gap_days": 7, "customers": "none"})]


@pytest.mark.parametrize(("call", "word"), [
    (lambda a: a.supply_dependency(D1), "exactly one"),
    (lambda a: a.supply_dependency(D1, sit_key="PHSIT-000005", sub_key="PHSUB-000001"), "exactly one"),
    (lambda a: a.supply_signals(D1, "PHSIT-000005"), "itm_key"),
    (lambda a: a.supply_signals("2026-02-30", "PHITM-000001"), "calendar day"),
    (lambda a: a.supply_signals(None, "PHITM-000001"), "as_of"),
    (lambda a: a.cover_projection(D1, "PHITM-000001", customers="some"), "customers"),
    (lambda a: a.cover_projection(D1, "PHITM-000001", gap_days=366), "gap_days"),
    (lambda a: a.cover_projection(D1, "PHITM-000001", gap_days=True), "gap_days"),
    (lambda a: a.cover_projection(D1, "PHITM-000001", horizon_days=0), "horizon_days"),
    (lambda a: a.item_profile(D1, "PHITM-000001", top=51), "top"),
    (lambda a: a.item_profile(D1, "PHITM-000001", top="3"), "top"),
    (lambda a: a.customer_exposure(D1, "PHCUS-000044", window_days=0), "window_days"),
    (lambda a: a.batch_trace(D2), "exactly one"),
    (lambda a: a.batch_dossier(D2, bat_key="PHBAT-000001", rcl_key="PHRCL-000003"), "exactly one"),
    (lambda a: a.list("people"), "people"),
    (lambda a: a.list("item", q="a"), "q must be"),
    (lambda a: a.list("item", q="ab\ncd"), "q must be"),
    (lambda a: a.list("item", limit=201), "limit"),
    (lambda a: a.list("item", limit=0), "limit"),
    (lambda a: a.list("item", **{"bad name": "x"}), "filter"),
    (lambda a: a.list("item", limit_=1, Name="x"), "filter"),
    (lambda a: a.list("item", description=["a", "b"]), "filter"),
    (lambda a: a.get("item", "PHSIT-000005"), "itm_key"),
    (lambda a: a.get("people", "x"), "people"),
])
def test_a_wrong_value_is_refused_before_anything_is_sent(call, word):
    fake = RecordedApi()
    with pytest.raises(Exception, match=word) as e:
        call(PharmaApi(fake))
    assert isinstance(e.value, ApiBadRequest) or type(e.value).__name__ == "FrameError"
    assert fake.calls == [], "the refusal came after a call"


def test_a_day_after_the_data_date_is_refused_once_the_data_date_is_known_and_by_the_api_before():
    fresh = PharmaApi(RecordedApi())
    with pytest.raises(ApiBadRequest) as e:      # the API says it: 422, with its own advice
        fresh.item_profile("2026-12-31", "PHITM-000001")
    assert e.value.status == 422 and e.value.code == "as_of_after_data_date" and "2026-11-30" in str(e.value)
    known = PharmaApi(RecordedApi())
    known.health()
    fake = known._client
    n = len(fake.calls)
    with pytest.raises(Exception, match="data date"):
        known.item_profile("2026-12-31", "PHITM-000001")
    assert len(fake.calls) == n


def test_the_problems_of_the_api_become_the_errors_of_the_estate_with_the_advice_of_the_api():
    api = PharmaApi(RecordedApi())
    with pytest.raises(ApiNotFound) as e:
        api.case_log("2026-10-01", "PHCAS-000008")
    assert e.value.code == "case_not_open_yet" and "2026-11-09" in str(e.value) and e.value.path == "/case-log"
    with pytest.raises(ApiNotFound) as e:
        api.get("item", "PHITM-999999")
    assert e.value.code == "not_found" and "items list" in str(e.value)


def test_every_recorded_problem_maps_by_its_status_and_names_its_code_and_advice():
    problems = [c for c in CALLS.values() if c["status"] != 200]
    assert len(problems) >= 10
    classes = {400: ApiBadRequest, 422: ApiBadRequest, 404: ApiNotFound}
    for c in problems:
        err = _problem(c["status"], c["body"], c["request"].split("?")[0], {})
        assert type(err) is classes[c["status"]] and err.code == c["body"]["code"] and c["body"]["try"] in str(err) and err.status == c["status"]


@pytest.mark.parametrize(("status", "cls"), [(401, ApiRefused), (403, ApiRefused), (302, ApiRefused), (429, ApiUnavailable), (500, ApiUnavailable), (503, ApiUnavailable)])
def test_the_other_statuses_map_to_refused_and_unavailable(status, cls):
    assert type(_problem(status, {"code": "x", "detail": "d", "try": "t"}, "/health", {})) is cls
    assert type(_problem(status, None, "/health", {})) is cls      # no problem document: still an error that names the status


class _Stub:
    def __init__(self, *bodies, status=200):
        self.bodies, self.status, self.calls = list(bodies), status, []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        body = self.bodies.pop(0) if len(self.bodies) > 1 else self.bodies[0]

        class R:
            status_code, headers = self.status, {}

            def json(_):
                if isinstance(body, Exception):
                    raise body
                return body
        return R()


def test_an_answer_that_is_not_json_or_not_an_object_or_not_a_page_is_not_taken_for_one():
    with pytest.raises(ApiTruncated, match="JSON object"):
        PharmaApi(_Stub(ValueError("x"))).health()
    with pytest.raises(ApiTruncated, match="JSON object"):
        PharmaApi(_Stub([1, 2])).health()
    with pytest.raises(ApiTruncated, match="not a page"):
        PharmaApi(_Stub({"as_of": None})).list("item")
    with pytest.raises(ApiTruncated, match="enums"):
        PharmaApi(_Stub({"x": 1})).enums()


def test_a_restricted_column_in_an_answer_is_refused_not_shown():
    for body in ({"items": [{"itm_key": "PHITM-000001", "base_salary": 1}], "next_cursor": None}, {"item": {"nested": [{"birth_date": "1980-01-01"}]}}):
        with pytest.raises(RestrictedColumnRefusal, match="restricted"):
            PharmaApi(_Stub(body)).list("item") if "items" in body else PharmaApi(_Stub(body)).get("item", "PHITM-000001")


def test_a_client_without_get_or_api_is_refused_at_once():
    with pytest.raises(ApiBadRequest, match="neither"):
        PharmaApi(object())


def test_a_connection_that_fails_is_unavailable_not_a_crash():
    class Down:
        def get(self, path, params=None):
            raise ConnectionRefusedError("no route")
    with pytest.raises(ApiUnavailable, match="no answer"):
        PharmaApi(Down()).health()


# ---- the table calls ---------------------------------------------------------------------------------------------------------------------------
def test_a_page_has_its_items_its_cursor_and_the_answer_it_came_from():
    api = PharmaApi(RecordedApi())
    page = api.list("item", limit=5)
    assert isinstance(page, Page) and len(page.items) == 5 and page.next_cursor == "PHITM-000005" and page.answer.operation == "listItems"
    second = api.list("item", limit=5, cursor=page.next_cursor)
    assert [i["itm_key"] for i in page.items + second.items] == sorted(i["itm_key"] for i in page.items + second.items)
    assert not {i["itm_key"] for i in page.items} & {i["itm_key"] for i in second.items}


@pytest.mark.parametrize("entity", ["substance", "item", "site", "supplier", "purchase_order", "customer", "case", "batch"])
def test_every_entity_lists_and_gets_one_record_by_its_key(entity):
    from halvaro.pharma import ENTITIES
    e, api = ENTITIES[entity], PharmaApi(RecordedApi())
    page = api.list(entity, limit=5)
    key = page.items[0][e.key_column]
    one = api.get(entity, key)
    assert one.body["item"][e.key_column] == key and one.operation.startswith("get")


def test_q_and_the_filters_go_through_as_the_api_takes_them():
    fake = RecordedApi()
    api = PharmaApi(fake)
    assert all("qorvel" in str(i).lower() for i in api.list("item", q="qorvel", limit=5).items)
    assert {i["case_type"] for i in api.list("case", case_type="recall", limit=5).items} == {"recall"}
    api.list("item", description="contains:tablet", limit=2)
    api.list("batch", expiry_on="gte:2029-06-01", limit=3)
    api.list("customer", customer_type="in:pharmacy,hospital_pharmacy", limit=2)
    api.list("purchase_order", ordered_on="between:2026-11-01,2026-11-09", limit=3)
    api.list("case", closed_on="isnull:true", limit=3)
    assert api.list("item", q="zzzzzz", limit=5).items == ()


def test_a_list_as_of_a_day_carries_provenance_and_without_a_day_it_does_not():
    api = PharmaApi(RecordedApi())
    assert api.list("item", limit=5).answer.provenance is None
    assert api.list("item", as_of=D1, limit=2).answer.provenance.as_of == D1


def test_the_api_refuses_what_the_client_cannot_know():
    api = PharmaApi(RecordedApi())
    with pytest.raises(ApiBadRequest) as e:
        api.list("item", nosuchfield="x")
    assert e.value.code == "bad_filter" and "description" in str(e.value)


def test_pages_stop_at_the_guard_and_never_hand_back_a_shorter_list():
    api = PharmaApi(RecordedApi())
    seen = []
    with pytest.raises(ApiTruncated, match="more than 2 pages"):
        for page in api.pages("item", limit=5, max_pages=2):
            seen.append(page)
    assert len(seen) == 2 and seen[0].next_cursor == "PHITM-000005"


def test_pages_refuse_a_cursor_that_does_not_advance():
    stuck = {"as_of": None, "items": [{"itm_key": "PHITM-000001"}], "next_cursor": "PHITM-000001"}
    with pytest.raises(ApiTruncated, match="does not advance"):
        list(PharmaApi(_Stub(stuck)).pages("item", limit=1))


def test_pages_follow_to_the_last_page_when_the_api_ends_the_list():
    pages = [{"as_of": None, "items": [{"k": 1}], "next_cursor": "a"}, {"as_of": None, "items": [{"k": 2}], "next_cursor": "b"}, {"as_of": None, "items": [], "next_cursor": None}]
    stub = _Stub(*pages)
    assert [len(p.items) for p in PharmaApi(stub).pages("item", limit=1)] == [1, 1, 0]
    assert [c[1].get("cursor") for c in stub.calls] == [None, "a", "b"]


def test_the_enums_and_the_health_are_read_without_a_day():
    api = PharmaApi(RecordedApi())
    enums = api.enums()
    assert "case_type" in str(enums) and isinstance(enums, dict)
    assert api.health()["status"] == "ok"


# ---- the client of the estate (EstateClient) ---------------------------------------------------------------------------------------------------------
def test_an_estate_client_gets_the_same_answers_and_sends_its_token():
    transport = RecordedTransport()
    estate = EstateClient(token=StaticToken("t0ken"), transport=transport)
    api = PharmaApi(estate)
    answer = api.supply_signals(D1, "PHITM-000002")
    assert answer.body == recorded("/supply-signals", as_of=D1, itm_key="PHITM-000002")["body"] and answer.data_date == "2026-11-30"
    assert transport.headers[0]["Authorization"] == "Bearer t0ken"
    assert transport.calls == [canonical("/supply-signals", {"as_of": D1, "itm_key": "PHITM-000002"})]


def test_an_estate_client_turns_a_problem_into_the_same_error():
    api = PharmaApi(EstateClient(token=StaticToken("t0ken"), transport=RecordedTransport()))
    with pytest.raises(ApiNotFound) as e:
        api.get("item", "PHITM-999999")
    assert e.value.code == "not_found" and "items list" in str(e.value)
