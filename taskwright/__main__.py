"""Taskwright command line."""

import argparse
import io
import sys
from pathlib import Path

from . import core, models
from .store import write_bytes, write_json


def parser():
    root = argparse.ArgumentParser(prog="taskwright", description="Build reviewed task environments.")
    commands = root.add_subparsers(dest="command", required=True)
    studio = commands.add_parser("studio", help="Open the local case editor")
    studio.add_argument("--cases", type=Path, default=Path("cases"))
    studio.add_argument("--port", type=int, default=8020)
    init = commands.add_parser("init", help="Create a draft case JSON")
    init.add_argument("path", type=Path)
    init.add_argument("--id", required=True)
    init.add_argument("--title", required=True)
    init.add_argument("--domain", required=True)
    suggest = commands.add_parser("suggest", help="Write a case copy with model-proposed draft cuts")
    suggest.add_argument("case", type=Path)
    suggest.add_argument("--model", required=True)
    suggest.add_argument("--count", type=int, choices=range(1, 11), default=3, metavar="1-10")
    suggest.add_argument("--out", type=Path, required=True)

    def cut_command(name, help_text):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("case", type=Path)
        command.add_argument("cut")
        return command

    cut_command("qa", "Print checks and review status for a cut")
    review = cut_command("review", "Approve a cut or request changes")
    review.add_argument("decision", choices=["approved", "changes-requested"])
    review.add_argument("--reviewer", required=True)
    review.add_argument("--notes", default="")
    export = cut_command("export", "Write an agent workspace ZIP")
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--draft", action="store_true", help="Export a QA-passing cut for calibration")
    grader = cut_command("grader", "Write the approved cut's private grading JSON")
    grader.add_argument("--out", type=Path, required=True)

    attempt = cut_command("attempt", "Generate a blind attempt")
    critique = cut_command("critique", "Propose criteria using a different model family")
    critique.add_argument("attempt", type=Path)
    for command in (attempt, critique):
        command.add_argument("--model", required=True)
        command.add_argument("--family", required=True)
        command.add_argument("--out", type=Path, required=True)
    calibrate = cut_command("calibrate", "Grade the reference and attempts from at least two model families")
    calibrate.add_argument("attempts", type=Path, nargs="+")
    calibrate.add_argument("--judge", required=True)
    calibrate.add_argument("--out", type=Path, required=True)
    return root


def run(args):
    if args.command == "studio":
        from .studio import serve

        serve(args.cases, args.port)
        return 0
    if args.command == "init":
        write_json(args.path, core.new_case(args.id, args.title, args.domain))
        return 0

    case = core.load(args.case)
    if args.command == "suggest":
        if args.out.exists():
            raise core.TaskError(f"{args.out} already exists.")
        if args.out.name != f"{case['id']}.json":
            raise core.TaskError("Name the case copy after its case ID and save it in a separate directory.")
        write_json(args.out, models.suggest(models.ChatEndpoint(), case, args.model, args.count))
        return 0
    cut = core.find_cut(case, args.cut)
    if args.command == "qa":
        status = core.status(case, cut)
        print(core.json_bytes(status).decode(), end="")
        return int(bool(status["issues"]))
    if args.command == "review":
        core.review(case, cut, args.decision, args.reviewer, args.notes)
        write_json(args.case, case, overwrite=True)
        return 0
    if args.command == "export":
        bundle = io.BytesIO()
        core.export_task(case, cut, bundle, draft=args.draft)
        write_bytes(args.out, bundle.getvalue(), overwrite=False)
        return 0
    if args.command == "grader":
        if core.status(case, cut)["state"] != "approved":
            raise core.TaskError("Approve this version before exporting its grader.")
        write_json(args.out, core.grader(case, cut))
        return 0

    if args.out.exists():
        raise core.TaskError(f"{args.out} already exists.")
    endpoint = models.ChatEndpoint()
    if args.command == "attempt":
        artifact = models.attempt(endpoint, case, cut, args.model, args.family)
    elif args.command == "critique":
        artifact = models.critique(endpoint, case, cut, core.read_json(args.attempt), args.model, args.family)
    else:
        attempts = [core.read_json(path) for path in args.attempts]
        artifact = models.calibrate(endpoint, case, cut, attempts, args.judge)
    write_json(args.out, artifact)
    return 0


def main():
    args = parser().parse_args()
    try:
        return run(args)
    except (OSError, ValueError, OverflowError) as error:
        print(f"taskwright: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
