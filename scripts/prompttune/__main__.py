import json
import sys
from pathlib import Path

if not __package__:  # `python3 scripts/prompttune <event>` runs this file without a package context
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from prompttune.__main__ import main

    sys.exit(main())

from . import cache_dir, remember, settings_path, state_dir, tune  # noqa: E402


def main(argv=None):
    event = (argv or sys.argv[1:] or [""])[0]
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if event == "model":
        sys.stdout.write(remember(payload, cache_dir(), state_dir()))
        return 0
    if event == "prompt":
        sys.stdout.write(tune(payload, cache_dir(), settings_path()))
        return 0
    sys.stderr.write(f"prompttune: unknown event {event!r}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
