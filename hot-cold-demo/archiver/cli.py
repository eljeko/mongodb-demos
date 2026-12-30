import argparse
import json
from datetime import datetime
from .bootstrap import bootstrap_cluster
from .config import T0, T1
from .db import database_health, snapshot
from .query import run_query
from .rotation import add_t1_events, preview, resume, rotate
from .setup import prepare_cold, seed_initial
from .state import read_state
from .state import exclusive_job, state_dir
from .verify import verify_integrity


def output(value):
    print(json.dumps(value, default=str, indent=2))


def main():
    parser = argparse.ArgumentParser(description="MongoDB hot/cold demonstration CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bootstrap")
    sub.add_parser("seed")
    sub.add_parser("prepare")
    rotate_parser = sub.add_parser("rotate")
    rotate_parser.add_argument("--as-of", choices=["T0", "T1"], default="T0")
    rotate_parser.add_argument("--pause", action="store_true")
    sub.add_parser("resume")
    sub.add_parser("add-t1")
    sub.add_parser("status")
    sub.add_parser("verify")
    sub.add_parser("quiesce")
    sub.add_parser("unquiesce")
    args = parser.parse_args()

    if args.command == "bootstrap":
        value = bootstrap_cluster()
    elif args.command == "seed":
        value = seed_initial()
    elif args.command == "prepare":
        value = prepare_cold()
    elif args.command == "rotate":
        value = rotate(T0 if args.as_of == "T0" else T1, args.pause)
    elif args.command == "resume":
        value = resume()
    elif args.command == "add-t1":
        value = add_t1_events()
    elif args.command == "verify":
        value = verify_integrity()
        output(value)
        raise SystemExit(0 if value["passed"] else 1)
    elif args.command == "quiesce":
        (state_dir() / "stop.requested").touch()
        with exclusive_job(blocking=True):
            value = {"safe": True, "message": "No archive batch is mutating data"}
    elif args.command == "unquiesce":
        (state_dir() / "stop.requested").unlink(missing_ok=True)
        value = {"ready": True, "message": "Archive jobs are enabled"}
    else:
        value = {"health": database_health(), "data": snapshot(), "state": read_state()}
    output(value)


if __name__ == "__main__":
    main()
