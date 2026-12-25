"""The command line and safety checks of studentwork.py.

Kept apart from studentwork.py so that they can be tested without importing
the script that downloads student records. This module never contacts Canvas.
"""

import argparse
import os
import sys
from pathlib import Path

FERPA_NOTICE = """\
FERPA: this script downloads student submissions, scores and comments, which are
education records. Only the instructor runs it, by hand. AI agents must never run
it, read its output, or open the files it downloads. See AGENTS.md."""

# Percentiles to sample, by the name of the folder each example goes in.
PERCENTILES = {"Poor": 0.25, "Average": 0.50, "Good": 0.95}


def git_tree(folder):
    """The nearest folder at or above `folder` that holds a .git, or None.

    `folder` need not exist yet. A .git is a file in a worktree or submodule.
    """
    folder = Path(folder).expanduser().resolve()
    return next((p for p in [folder, *folder.parents] if (p / ".git").exists()), None)


def parse(argv=None, environ=os.environ, interactive=None):
    """The parsed arguments, or an exit with the reason the run is refused."""
    parser = argparse.ArgumentParser(
        prog="studentwork.py",
        description=FERPA_NOTICE + "\n\nDownloads three graded examples of each named "
        "assignment, chosen by score: " +
        ", ".join(f"{name} ({p:.0%})" for name, p in PERCENTILES.items()) + ".",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="the Canvas host, e.g. https://yourschool.instructure.com")
    parser.add_argument("course_id", type=int)
    parser.add_argument("folder", type=Path,
                        help="where to save the files; must be outside every git repository")
    parser.add_argument("assignments", nargs="+", metavar="ASSIGNMENT",
                        help="assignment names, as Canvas shows them")
    parser.add_argument("--keychain-service", default="canvas-token",
                        help="keychain or keyring item that holds the Canvas token")
    args = parser.parse_args(argv)

    if interactive is None:
        interactive = sys.stdin.isatty()
    if environ.get("CLAUDECODE") or not interactive:
        sys.exit(FERPA_NOTICE + "\nRefused: run it yourself, in a terminal.")
    if not args.url.startswith("https://"):
        sys.exit(f"The Canvas host must be an https:// address, not {args.url!r}.")
    args.folder = args.folder.expanduser().resolve()
    tree = git_tree(args.folder)
    if tree is not None:
        sys.exit(f"Refused: {args.folder} is inside the git repository {tree}, where student "
                 "records could be committed. Choose a folder outside every repository.")
    return args
