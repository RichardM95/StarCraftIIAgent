"""Install or check the pinned compiler from an explicitly supplied local ZIP."""
from pathlib import Path
import sc2_environment as env

from sc2_i18n import UIArgumentParser


def main():
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Local source ZIP from the pinned GitHub revision")
    args = parser.parse_args()
    args.repair = bool(args.archive)
    args.compiler_archive = args.archive
    try:
        if args.repair:
            with env.process_lock(env.local(env.STATE / "environment.lock"), timeout=120):
                result = env.frontend(args)
        else:
            result = env.frontend(args)
        print(result["compiler"], result["revision"], result["archive"])
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
