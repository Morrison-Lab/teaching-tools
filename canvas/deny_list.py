#!/usr/bin/env python3
"""Check that Claude Code settings refuse the canvas-cli commands that read student records.

    python3 canvas/deny_list.py ../mlg/.claude/settings.json          # list missing rules
    python3 canvas/deny_list.py ../mlg/.claude/settings.json --write  # add them

student_records.csv lists the commands and flags, and canvas_cli/commands.txt
the aliases canvas-cli gives them. The check reads and writes only the
settings file. It contacts no server, and leaves every other rule alone.
"""

import argparse
import csv
import itertools
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDS = HERE / "student_records.csv"
COMMANDS = HERE / "canvas_cli" / "commands.txt"

def read_commands(path=COMMANDS):
    """canvas-cli's commands: full name -> aliases of its last word."""
    out = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r"([^\[:]+?)(?: \[([^\]]*)\])?:.*", line)
        out[m[1]] = (m[2] or "").split()
    return out


def spellings(name, commands):
    """`name` and every way to write it with aliases: 'quizzes submissions' ->
    also 'quiz submissions', 'quizzes sub' and 'quiz sub'."""
    words = name.split()
    choices = [[word, *commands.get(" ".join(words[:i + 1]), [])] for i, word in enumerate(words)]
    return [" ".join(c) for c in itertools.product(*choices)]


def deny_rules():
    """The rules, in the list's order.

    canvas-cli accepts a flag between any two words of a command (`canvas
    --quiet users list`, `canvas quizzes -o json submissions list`), which
    would get past a rule for the words alone. So a flag is refused wherever
    the next word could complete a listed command.
    """
    commands = read_commands()
    rules = ["Bash(canvas -*)"]
    with RECORDS.open(newline="") as f:
        for row in csv.DictReader(f):
            if row["kind"] == "command":
                words = row["name"].split()
                for n in range(1, len(words)):
                    rules += [f"Bash(canvas {s} -*)" for s in spellings(" ".join(words[:n]), commands)]
                rules += [f"Bash(canvas {s}:*)" for s in spellings(row["name"], commands)]
            else:
                rules.append(f"Bash(canvas *{row['name']}*)")
    return list(dict.fromkeys(rules))


def same(rule):
    """Claude Code reads 'x:*' and 'x *' alike."""
    return re.sub(r":\*\)$", " *)", rule)


def missing(settings):
    have = {same(r) for r in settings.get("permissions", {}).get("deny", [])}
    return [r for r in deny_rules() if same(r) not in have]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("settings", type=Path, help="a repository's .claude/settings.json")
    p.add_argument("--write", action="store_true", help="add the missing rules to the file")
    args = p.parse_args()
    if args.settings.exists():
        settings = json.loads(args.settings.read_text())
    elif args.write:
        settings = {}
    else:
        sys.exit(f"{args.settings} does not exist, so it refuses nothing")
    rules = missing(settings)
    if not rules:
        print(f"{args.settings} refuses every listed command")
    elif args.write:
        settings.setdefault("permissions", {}).setdefault("deny", []).extend(rules)
        args.settings.parent.mkdir(parents=True, exist_ok=True)
        args.settings.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
        print(f"added {len(rules)} rules to {args.settings}")
    else:
        print("\n".join(rules))
        sys.exit(f"{args.settings} lacks these {len(rules)} rules; add them with --write")


if __name__ == "__main__":
    main()
