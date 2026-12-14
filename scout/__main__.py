"""Run an interactive research thread and write the final brief."""

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from .presentation import markdown, save_brief
from .runtime import pending_questions, resume, setup, start
from .schema import HiringRequest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True)
    parser.add_argument("--location", required=True)
    parser.add_argument("--country", default="us")
    parser.add_argument("--seniority", default="any", choices=["any", "junior", "mid", "senior", "lead"])
    parser.add_argument("--work-mode", default="any", choices=["any", "remote", "hybrid", "on-site"])
    parser.add_argument("--currency")
    parser.add_argument("--target", type=int, default=40)
    parser.add_argument("--source", choices=["remotive", "himalayas", "adzuna"])
    parser.add_argument("--output", type=Path, default=Path("runs/latest"))
    parser.add_argument("--answers", type=json.loads, help='Optional first-round answers as JSON, e.g. {"role":"Data Engineer"}')
    args = parser.parse_args()
    try:
        request = HiringRequest(
            role=args.role.strip(), location=args.location.strip(), country=args.country.lower(),
            seniority=args.seniority, work_mode=args.work_mode,
            currency=args.currency.upper() if args.currency else None, target=args.target,
        )
        graph = setup(args.source)
    except (ValueError, ValidationError) as exc:
        parser.error(str(exc))

    config, state = start(graph, request)
    supplied_answers = args.answers
    while questions := pending_questions(state):
        print("\nClarification required")
        try:
            answers = {}
            for question in questions:
                name, prompt = question["field"], question["prompt"]
                if isinstance(supplied_answers, dict) and name in supplied_answers:
                    answers[name] = supplied_answers[name]
                    print(f"{prompt}\n> {answers[name]}")
                else:
                    answers[name] = input(f"{prompt}\n> ")
        except (EOFError, KeyboardInterrupt):
            print("\nRun ended while waiting for clarification.")
            return 2
        supplied_answers = None
        state = resume(graph, config, answers)
    brief = state["brief"]
    save_brief(brief, args.output)
    print(markdown(brief))
    print(f"Saved brief.md and brief.json to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
