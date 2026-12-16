---
name: halvaro-pharma
description: Use when a task needs a function of the halvaro-pharma library (Pharma library). Read-only client and loaders for the Halvaro Pharma estate: supply, stock, cases and batches, as frames with provenance. Check these functions before you write your own version.
---
# Pharma library: functions of halvaro-pharma

Fictional company, synthetic data. This skill belongs to the installed version of the package and was generated from its docstrings.

## When to use

A task needs one of the rules in the table below. Look here first. If the function you need is not in the table, say so and ask for it to be added (the harvest loop of the app
template); do not write a private copy of the rule.

## How to call

- Import from the package: `from halvaro.pharma import <name>` (names in the table below).
- The functions of the table below read nothing. Data comes through the client: `PharmaApi(client)` (`client` is an `EstateClient`, the caller chose the token), the loaders `halvaro.pharma.load` (frames with provenance) and the view helpers `halvaro.pharma.cockpit` (frames of an answer). The library reads no credential, file or environment.
- Legal values are facts read with `halvaro.core.fact(id)`. Never type one; report its status, and say VERIFY when it is not verified.
- Errors are `FrameError` and name the column or value that is wrong. Fix the input, do not catch and ignore the error.
- Results are typed models: a container of rows is read like a tuple and `to_frame()` gives the DataFrame; every field has a description and a unit (`references/results.md`).

## Which call answers which question

| Question | Call |
|---|---|
| Which customers run out of an item as of a day? | `api.cover_projection(as_of, itm_key, customers="running_out")`, then `cockpit.customers_running_out(answer)` (`runs_out_day` is the integer day after as_of, `runs_out_on` the date) |
| How many customers run out, as the API counts them? | `cockpit.headline(answer)["n_customers_running_out"]` |
| Which items depend on a site or a substance? | `api.supply_dependency(as_of, sit_key=...)`, `cockpit.dependency(answer)` |
| What do the signals say about an item? | `api.supply_signals(as_of, itm_key)`, `cockpit.signals`, `cockpit.score_components`, `cockpit.internal_warnings` |
| What was decided in a case? | `api.case_dossier(as_of, cas_key)`, `cockpit.case_options(answer)` |
| Who got a batch, which recall steps are open? | `api.batch_trace(as_of, bat_key=... or rcl_key=...)`, `cockpit.batch_customers`, `cockpit.recall_steps` |
| What did a customer receive? | `api.customer_exposure(as_of, cus_key)`, `cockpit.exposure(answer, "received")` (also `open_cases`, `recalled_batches`) |
| Cases, items, batches... as a table, with a search or a filter | `load.cases(api, case_type="recall")`, `load.items(api, q="text")` and the six other loaders |
| Which warehouses hold an item, and when does the stock run out? | `api.item_profile(as_of, itm_key, top=3)`, `cockpit.cover_by_warehouse(answer)` (`runs_out_on` is None when the API gives no run-out day) |
| Which days can a page offer? | `cockpit.as_of_choices(data_date)`; read the pick with `cockpit.as_of_of(value, data_date)` (never raises, never after the data date) |
| Where does a number on a screen come from? | `cockpit.trace(answer, field, table=...)` |

A list of an answer is cut by `top` (default 10, at most 50): `frame.attrs["shown"]` and `["total"]` say by how much. Check a key or a day first with `check_key` and `check_as_of`. A day after the data date is refused locally only once the client knows the data date (`api.data_date`, set by the first answer, for example `api.health()`); before that the API refuses it. Local checks raise `FrameError` (a key or day in the wrong form) or `ApiBadRequest` (a range, an anchor, a filter); the API's own refusals are `ApiBadRequest`, `ApiNotFound`, `ApiRefused`, `ApiUnavailable`.

## Functions

| Function | Use this when | Returns |
|---|---|---|
| [`check_key`](references/check_key.md) | Use this when you need to know that a key has the form the pharma API accepts for its column, before you send it. | `str` |
| [`check_as_of`](references/check_as_of.md) | Use this when you need the as-of day of a call as a real date, and want a day after the data date refused before the call. | `dt.date` |

## Reference pages

- One page per function in `references/`.
- `references/results.md`: the result models with the description and unit of every field.
