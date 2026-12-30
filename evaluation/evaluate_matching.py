"""Run the labeled synthetic CV matching evaluations without any external calls."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict

from jobtrack.matching.pdf import CVPage
from jobtrack.matching.providers import MockProvider
from jobtrack.matching.schemas import Assessment, CVEvidence, Requirement, SkillStatus
from jobtrack.matching.service import match_cv


class Example(TypedDict):
    id: str
    job: str
    skill: str
    cv: str
    expected: str
    cite: NotRequired[str]


@dataclass(frozen=True)
class CitationReplay:
    example: Example
    label = "Synthetic citation replay"
    external_destination = None

    def assess(self, pages: tuple[CVPage, ...], job_description: str) -> Assessment:
        return Assessment(requirements=[Requirement(
            skill=self.example["skill"], priority="required", job_quote=self.example["job"],
            cv_evidence=CVEvidence(page=1, quote=self.example.get("cite", self.example["cv"])),
        )])


def load_examples(name: str) -> list[Example]:
    return json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))


def classify(example: Example, *, replay: bool = False) -> str:
    provider = CitationReplay(example) if replay else MockProvider()
    result = match_cv(provider, (CVPage(1, example["cv"]),), "Required: " + example["job"])
    if len(result.findings) != 1:
        return "unexpected requirement count"
    return result.findings[0].status.value


def report(examples: list[Example], *, replay: bool) -> None:
    observations = [(example, classify(example, replay=replay)) for example in examples]
    correct = sum(predicted == example["expected"] for example, predicted in observations)
    demonstrated = SkillStatus.DEMONSTRATED.value
    binary_correct = sum((predicted == demonstrated) == (example["expected"] == demonstrated)
                         for example, predicted in observations)
    false_full_credit = sum(predicted == demonstrated and example["expected"] != demonstrated
                            for example, predicted in observations)
    non_demonstrated = sum(example["expected"] != demonstrated for example in examples)
    statuses = [status.value for status in SkillStatus]
    confusion = Counter((example["expected"], predicted) for example, predicted in observations)
    print(f"{'Citation replay' if replay else 'Local mock'}")
    print(f"  Exact label accuracy: {correct}/{len(examples)} ({correct / len(examples):.1%})")
    print(f"  Demonstrated vs. other accuracy: {binary_correct}/{len(examples)} ({binary_correct / len(examples):.1%})")
    print(f"  False full credit: {false_full_credit}/{non_demonstrated}")
    print("  Expected ↓ / predicted →  " + "  ".join(f"{status:>12}" for status in statuses))
    for expected in statuses:
        counts = "  ".join(f"{confusion[expected, predicted]:>12}" for predicted in statuses)
        print(f"  {expected:>24}  {counts}")
    for example, predicted in observations:
        if predicted != example["expected"]:
            print(f"  {example['id']}: expected {example['expected']}, got {predicted}")


def main() -> None:
    for name in ("cv_matching_cases.json", "cv_matching_challenge.json"):
        print(name)
        examples = load_examples(name)
        report(examples, replay=False)
        report(examples, replay=True)


if __name__ == "__main__":
    main()
