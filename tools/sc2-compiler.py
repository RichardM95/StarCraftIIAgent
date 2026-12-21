"""Check the bundled SC2Compiler core or recover it from local Git."""
import sc2_environment as env

from sc2_i18n import UIArgumentParser


def main():
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="Recover SC2Compiler from local Git HEAD")
    args = parser.parse_args()
    try:
        if args.repair:
            with env.process_lock(env.local(env.STATE / "environment.lock"), timeout=120):
                result = env.sc2_compiler(args)
        else:
            result = env.sc2_compiler(args)
        print(result["compiler"], result["revision"], result["source"])
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
