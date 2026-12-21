"""Check the bundled SC2Compiler core or recover it from local Git."""
import sc2_environment as env

from sc2_i18n import UIArgumentParser


def main():
    parser = UIArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--status', action='store_true', help='Show resident compiler status')
    mode.add_argument('--stop', action='store_true', help='Stop the resident compiler service')
    mode.add_argument("--repair", action="store_true", help="Recover SC2Compiler from local Git HEAD")
    args = parser.parse_args()
    if args.stop or args.status:
        import json
        from sc2_compiler_service import request
        reply = request({'op': 'stop' if args.stop else 'status'})
        print(json.dumps(reply if reply is not None else {'running': None, 'available': False}))
        return int(reply is None)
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
