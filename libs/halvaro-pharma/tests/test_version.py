"""Version from a Git tag (standard 1.4): the configuration, the tag rule halvaro-pharma/v<major>.<minor>.<patch>, the fallback, and the build output kept out of Git."""
from __future__ import annotations

import re
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

LIB = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((LIB / "pyproject.toml").read_text(encoding="utf-8"))
SCM = PYPROJECT["tool"]["setuptools_scm"]


def test_the_version_is_dynamic_and_read_from_the_tag_by_a_pinned_setuptools_scm():
    assert "version" in PYPROJECT["project"]["dynamic"] and "version" not in PYPROJECT["project"]
    assert any(r.startswith("setuptools-scm==") for r in PYPROJECT["build-system"]["requires"])
    assert SCM["version_file"] == "src/halvaro/pharma/_version_scm.py" and SCM["fallback_version"]
    assert "halvaro-pharma/v*" in SCM["git_describe_command"], "only tags of this library count"


def test_the_tag_rule_takes_only_tags_of_this_library_with_three_numbers():
    rule = re.compile(SCM["tag_regex"])
    assert rule.match("halvaro-pharma/v1.2.3")["version"] == "1.2.3"
    for bad in ("halvaro-pharma/1.2.3", "halvaro-pharma/v1.2", "halvaro-other/v1.2.3", "v1.2.3", "halvaro-pharma/v1.2.3-rc1"):
        assert not rule.match(bad), bad


def test_the_build_output_is_git_ignored_and_the_fallback_is_the_configured_one():
    assert "_version_scm.py" in (LIB / ".gitignore").read_text(encoding="utf-8")
    text = (LIB / "src" / "halvaro" / "pharma" / "_version.py").read_text(encoding="utf-8")
    assert f'__version__ = "{SCM["fallback_version"]}"' in text
