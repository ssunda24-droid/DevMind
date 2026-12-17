"""Joining the parts of files the agent read into a short list of sources."""

from devmind_api.agents.sources import Source, add_source


def part(path: str, start: int, end: int, repo: str = "o/r") -> Source:
    return Source(repo=repo, path=path, start_line=start, end_line=end)


def joined(*parts: Source) -> list[tuple[str, str, int, int]]:
    sources: list[Source] = []
    for p in parts:
        add_source(sources, p)
    return [(s.repo, s.path, s.start_line, s.end_line) for s in sources]


def test_next_part_of_a_file_joins_the_earlier_one() -> None:
    assert joined(part("a.py", 1, 150), part("a.py", 151, 300)) == [
        ("o/r", "a.py", 1, 300)
    ]


def test_reading_the_same_lines_twice_lists_them_once() -> None:
    assert joined(part("a.py", 1, 150), part("a.py", 1, 150)) == [
        ("o/r", "a.py", 1, 150)
    ]


def test_separate_parts_stay_separate() -> None:
    assert joined(part("a.py", 1, 150), part("a.py", 301, 400)) == [
        ("o/r", "a.py", 1, 150),
        ("o/r", "a.py", 301, 400),
    ]


def test_a_part_that_fills_a_gap_joins_everything() -> None:
    assert joined(
        part("a.py", 1, 150), part("a.py", 301, 400), part("a.py", 151, 300)
    ) == [("o/r", "a.py", 1, 400)]


def test_different_files_and_repos_are_not_joined() -> None:
    assert joined(
        part("a.py", 1, 10), part("b.py", 1, 10), part("a.py", 1, 10, repo="x/y")
    ) == [("o/r", "a.py", 1, 10), ("o/r", "b.py", 1, 10), ("x/y", "a.py", 1, 10)]


def test_link_opens_the_lines_on_github() -> None:
    assert part("docs/my file#1.md", 5, 9).url == (
        "https://github.com/o/r/blob/HEAD/docs/my%20file%231.md?plain=1#L5-L9"
    )


def test_note_for_follow_ups_lists_the_newest_ten_files() -> None:
    from devmind_api.agents.sources import earlier_reading_note

    assert earlier_reading_note([]) == ""
    note = earlier_reading_note([part(f"f{n}.py", 1, 5) for n in range(12)])
    assert "f0.py" not in note and "f1.py" not in note
    listed = [line for line in note.splitlines() if line.startswith("- ")]
    assert listed[0] == "- o/r: f2.py lines 1-5"
    assert listed[-1] == "- o/r: f11.py lines 1-5"
    assert len(listed) == 10
