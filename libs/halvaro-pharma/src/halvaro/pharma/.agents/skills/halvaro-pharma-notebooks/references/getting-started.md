# Getting started with halvaro-pharma

Read-only client and loaders for the Halvaro Pharma estate: supply, stock, cases and batches, as frames with provenance.

## First steps

- Import from the package: `from halvaro.pharma import check_as_of, check_key`. The names of the export list are the contract.
- The library never reads data, files, credentials or the environment. Your app loads the tables and passes them in.
- An error names the column, the value and what is allowed. Fix the input, do not catch and ignore the error.

## Workflows (one notebook each)

- [From the pharma API to a cockpit table](api-to-cockpit-table.md): Which customers run out of an item within the horizon, as of a day, and where does each number on the screen come from?
- [Check a call to the pharma API before it is sent](check-a-call.md): Are the keys and the as-of day of a call to the pharma API in the form the API accepts, and what does the library say when they are not?

## Reference pages of the functions

- `halvaro-pharma/references/check_as_of.md`
- `halvaro-pharma/references/check_key.md`
