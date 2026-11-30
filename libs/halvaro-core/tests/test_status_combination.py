"""The status of a result that rests on several facts: combining is order free and associative, so the status of two results combined equals the status of all their facts, and no VERIFY is lost on the way."""
import itertools

import pandas as pd
import pytest
from halvaro.core import FrameError, check_key_column, combine_status

FACTS = ["verified", "VERIFY", "synthetic", "proposed", "ok"]


def test_the_status_of_results_combined_equals_the_status_of_all_their_facts_for_every_split():
    for n in range(5):
        for facts in itertools.product(FACTS, repeat=n):
            whole = combine_status(facts)
            for k in range(len(facts) + 1):
                left, right = facts[:k], facts[k:]
                assert combine_status([combine_status(left), combine_status(right)]) == whole, (facts, k)


def test_a_result_that_is_verify_and_synthetic_stays_so_when_combined_with_ok_or_with_itself():
    assert combine_status(["VERIFY+synthetic", "ok"]) == "VERIFY+synthetic"
    assert combine_status(["VERIFY+synthetic", "VERIFY+synthetic"]) == "VERIFY+synthetic"
    assert combine_status(["VERIFY", "synthetic"]) == "VERIFY+synthetic"
    assert combine_status(["ok", "ok"]) == "ok"


@pytest.mark.parametrize("text,want", [("VERIFY", "VERIFY"), ("verify", "VERIFY"), ("Verify", "VERIFY"), (" verify ", "VERIFY"), ("synthetic", "synthetic"), ("SYNTHETIC", "synthetic"),
                                       ("verify+SYNTHETIC", "VERIFY+synthetic"), ("proposed", "VERIFY"), ("verified", "ok"), ("ok", "ok")])
def test_the_letter_case_does_not_matter_and_one_text_is_one_status_not_its_letters(text, want):
    assert combine_status([text]) == want
    assert combine_status(text) == want


@pytest.mark.parametrize("junk", [None, 3, "", "bogus", float("nan"), ("VERIFY",)])
def test_a_value_that_is_no_status_is_ignored_as_the_docstring_says(junk):
    assert combine_status([junk]) == "ok"
    assert combine_status([junk, "VERIFY"]) == "VERIFY"


def test_check_key_column_says_what_it_wants_when_it_gets_a_series():
    with pytest.raises(FrameError, match="takes a frame and the name of the column, not Series"):
        check_key_column(pd.Series(["EMP-000001"]), "emp_key")
    assert check_key_column(pd.DataFrame({"emp_key": ["EMP-000001"]}), "emp_key").empty
