"""Load a definition exported by Studio or a Python caller. Synthetic read-only data."""

import argparse
import json
from pathlib import Path

from arcloom.contracts import Task
from arcloom_config import read_lock
from harness_desk import build_catalog, controls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("definition", type=Path)
    parser.add_argument("request")
    locks = parser.add_mutually_exclusive_group()
    locks.add_argument("--save-lock", type=Path)
    locks.add_argument("--lock", type=Path)
    args = parser.parse_args()
    catalog = build_catalog()
    try:
        doc = catalog.loads(args.definition.read_text(encoding="utf-8-sig"))
        expected = read_lock(args.lock) if args.lock else None
        with catalog.open(doc, expected=expected) as app:
            if args.save_lock:
                args.save_lock.parent.mkdir(parents=True, exist_ok=True)
                with args.save_lock.open("x", encoding="utf-8") as output:
                    json.dump(app.lock, output, ensure_ascii=False, indent=2)
            result = app.profile.build().run(Task("desk", args.request), control=controls())
            print(result.status, result.steps, result.tool_calls, result.answer)
            return 0 if result.status in ("completed", "needs_input") else 1
    except (OSError, ValueError, TypeError, ImportError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
