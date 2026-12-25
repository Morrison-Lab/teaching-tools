"""studentwork_args.py: arguments and refusals. No network and no student data.

These tests never import studentwork.py, which only the instructor runs.
"""

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import studentwork_args  # noqa: E402


def parse(folder, *assignments, environ=None, interactive=True, url="https://example.instructure.com"):
    return studentwork_args.parse([url, "1", str(folder), *(assignments or ["Homework 1"])],
                                  environ=environ or {}, interactive=interactive)


def test_reads_the_arguments(tmp_path):
    args = parse(tmp_path / "new", "Homework 1", "Homework 2")
    assert (args.course_id, args.folder) == (1, tmp_path / "new")
    assert args.assignments == ["Homework 1", "Homework 2"]
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("git_is_file", [False, True], ids=["clone", "worktree"])
def test_refuses_a_folder_in_a_git_tree(tmp_path, git_is_file):
    git = tmp_path / "repo" / ".git"
    git.parent.mkdir()
    git.write_text("gitdir: elsewhere") if git_is_file else git.mkdir()
    for folder in (git.parent, git.parent / "a" / "b"):
        with pytest.raises(SystemExit, match="inside the git repository"):
            parse(folder)


def test_refuses_a_link_into_a_git_tree(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "repo")
    with pytest.raises(SystemExit, match="inside the git repository"):
        parse(tmp_path / "link" / "work")


def test_refuses_an_agent_or_a_script(tmp_path):
    with pytest.raises(SystemExit, match="AI agents must never run"):
        parse(tmp_path, environ={"CLAUDECODE": "1"})
    with pytest.raises(SystemExit, match="in a terminal"):
        parse(tmp_path, interactive=False)


def test_refuses_a_host_without_https(tmp_path):
    with pytest.raises(SystemExit, match="https"):
        parse(tmp_path, url="http://example.instructure.com")


def test_help_opens_with_the_ferpa_notice(capsys):
    with pytest.raises(SystemExit):
        studentwork_args.parse(["--help"])
    assert "Only the instructor runs it" in capsys.readouterr().out


def test_script_parses_and_checks_before_anything_else():
    """Read as text, never imported: it compiles, has no debugger or key in it,
    and main() starts with the checks above."""
    source = (ROOT / "studentwork.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "pdb" not in imported
    assert "API_KEY" not in source and "wwu.instructure" not in source
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    assert ast.get_docstring(main)
    assert ast.unparse(main.body[1]) == "args = parse()"
    # The checked folder is the one the files go to.
    assert "download_submission_examples(canvas, requester, args.course_id, args.folder, " \
           "args.assignments)" in ast.unparse(main)
