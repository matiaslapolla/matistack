import json
import sys
from pathlib import Path

if not __package__:  # `python3 scripts/journal <event>` runs this file without a package context
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from journal.__main__ import main

    sys.exit(main())

from . import cache_dir, session_start, stop  # noqa: E402


def main(argv=None):
    event = (argv or sys.argv[1:] or [""])[0]
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if event == "session-start":
        sys.stdout.write(session_start(payload, cache_dir()))
        return 0
    if event == "stop":
        reason = stop(payload, cache_dir())
        if reason:
            sys.stderr.write(reason)
            return 2
        return 0
    sys.stderr.write(f"journal: unknown event {event!r}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
