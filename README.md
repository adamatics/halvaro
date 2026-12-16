# Halvaro libraries

Business logic libraries of Halvaro Infra, a fictional company: the demo of a FAIR estate on AdaLab by Adamatics. Every name, number and record of the
company is synthetic.

Six Python distributions, one folder each under `libs/`: halvaro-core, halvaro-delivery, halvaro-esg, halvaro-finance, halvaro-grid, halvaro-hr, halvaro-pharma. Each is released on its own, by a tag `<library>/vX.Y.Z`, and installed from the
index `halvaro/libs` on AdaLab's devpi service. The index holds the six libraries only; their dependencies (pandas and others) come from PyPI:

    pip install --index-url https://adalab.adamatics.com/devpi/halvaro/libs/+simple/ --extra-index-url https://pypi.org/simple/ halvaro-core==<version>

Start an app on AdaLab from a template under `templates/` (FastAPI, htmx, the estate client, the AdaLab deploy settings):

    pip install copier==9.14.3 && copier copy --trust gh:adamatics/halvaro my-app

An app proposes logic it needed back to a library with a harvest proposal (an issue with the label `harvest`, form in `.github/ISSUE_TEMPLATE/`).

This repository receives a filtered export of the libraries and templates from the closed repository where they are developed. Every commit here is one release tag
there (`halvaro-<library>/vX.Y.Z` for a library, `halvaro-template/vX.Y.Z` with `vX.Y.Z` for the templates). A pull request is welcome; an accepted change is carried back to the closed repository and comes back with the next export.

Exported from halvaro-hr/v1.1.0 (commit 797a3864783552fe8c550bc4bc4d15b42f383689).

Licence: Apache-2.0, see LICENSE.
