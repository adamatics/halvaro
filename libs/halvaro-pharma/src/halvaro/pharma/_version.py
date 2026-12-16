# Version of halvaro-pharma. The released version comes from the Git tag halvaro-pharma/v<major>.<minor>.<patch>: the build (setuptools-scm, see pyproject.toml) writes
# _version_scm.py next to this file (git-ignored) and it ends up in the wheel. A checkout that was not built uses the fallback below. Nobody edits a version number by hand: tag it.
try:
    from ._version_scm import __version__
except ImportError:  # not built from a tag
    __version__ = "0.1.0"
