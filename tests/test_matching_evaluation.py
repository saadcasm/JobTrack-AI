import pytest

from evaluation.evaluate_matching import Example, classify, load_examples


@pytest.mark.parametrize("replay", [False, True], ids=["mock", "citation-replay"])
@pytest.mark.parametrize("example", load_examples("cv_matching_cases.json"), ids=lambda example: example["id"])
def test_core_synthetic_cases(example: Example, replay: bool) -> None:
    assert classify(example, replay=replay) == example["expected"]


@pytest.mark.parametrize("replay", [False, True], ids=["mock", "citation-replay"])
def test_challenge_cases_do_not_award_unsupported_full_credit(replay: bool) -> None:
    examples = load_examples("cv_matching_challenge.json")
    false_full_credit = [example["id"] for example in examples
                         if example["expected"] != "demonstrated" and classify(example, replay=replay) == "demonstrated"]
    assert false_full_credit == []
