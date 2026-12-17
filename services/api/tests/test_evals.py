"""The eval scoring itself (no AI called): a wrong verdict would mislead us."""

from evals.cases import CASES, Case
from evals.run import check

CASE = Case(
    name="x",
    questions=["q"],
    why="test",
    all_of=["fastapi/routing.py", "3.11"],
    any_of=['""', "empty string"],
    none_of=["UploadFile"],
    max_tool_steps=2,
)


def test_a_good_answer_passes_ignoring_case_and_backticks() -> None:
    answer = "It's in `FastAPI/routing.py`, needs 3.11, default is an Empty String."
    assert check(CASE, answer, tool_steps=2) == []


def test_each_kind_of_problem_is_reported() -> None:
    answer = "It uses UploadFile."
    assert check(CASE, answer, tool_steps=5) == [
        "missing: fastapi/routing.py",
        "missing: 3.11",
        'missing one of: "", empty string',
        "made up: UploadFile",
        "used 5 tool steps (max 2)",
    ]


def test_case_names_are_unique_and_each_case_checks_something() -> None:
    assert len({c.name for c in CASES}) == len(CASES)
    for case in CASES:
        assert case.questions
        assert case.all_of or case.any_of or case.max_tool_steps is not None
