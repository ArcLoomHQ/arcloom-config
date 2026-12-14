"""Check, lock or run a profile selected by a local recipe."""

import argparse
import json
from pathlib import Path

from arcloom.contracts import Task

from . import assemble, preview, read_recipe, read_lock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("request", nargs="?")
    locks = parser.add_mutually_exclusive_group()
    locks.add_argument("--save-lock", type=Path)
    locks.add_argument("--lock", type=Path)
    locks.add_argument("--preview", action="store_true", help="Show metadata before executing any factory")
    args = parser.parse_args()
    try:
        if args.preview:
            print(json.dumps(preview(read_recipe(args.config)), indent=2))
            return 0
        expected = read_lock(args.lock) if args.lock else None
        with assemble(read_recipe(args.config), expected=expected) as app:
            if args.save_lock:
                with args.save_lock.open("x", encoding="utf8") as output:
                    json.dump(app.lock, output, ensure_ascii=False, indent=2)
            if args.request is None:
                print(json.dumps(app.lock, ensure_ascii=False, indent=2))
                return 0
            result = app.profile.build().run(Task("config", args.request))
            print(json.dumps({"status": result.status, "answer": result.answer,
                              "steps": result.steps, "tool_calls": result.tool_calls}))
            return 0 if result.status in ("completed", "needs_input") else 1
    except (ValueError, TypeError, ImportError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
