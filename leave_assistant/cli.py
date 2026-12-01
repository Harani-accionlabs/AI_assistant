"""Command-line tool for admins and for trying the write steps by hand.

  python -m leave_assistant.cli --user alice set-user --join-date 2024-03-04 --name "Alice"
  python -m leave_assistant.cli --user alice balance
  python -m leave_assistant.cli --user alice preview wellness "next friday"
  python -m leave_assistant.cli --user alice apply wellness "next friday" --reason "Family function"
  python -m leave_assistant.cli --user alice approve 1a2b3c4d
  python -m leave_assistant.cli --user alice list
"""
import argparse
import datetime
import json
import os
import pathlib

from .policy import load_policy
from .service import LeaveService
from .store import Store

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leave_assistant.cli")
    ap.add_argument("--user", default=os.environ.get("LEAVE_USER", "dev-user"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set-user"); s.add_argument("--name"); s.add_argument("--join-date")
    sub.add_parser("balance")
    sub.add_parser("policy")
    p = sub.add_parser("preview"); p.add_argument("type"); p.add_argument("start"); p.add_argument("end", nargs="?", default="")
    a = sub.add_parser("apply"); a.add_argument("type"); a.add_argument("start"); a.add_argument("end", nargs="?", default="")
    a.add_argument("--reason", default="")
    for name in ("approve", "reject", "cancel"):
        sub.add_parser(name).add_argument("leave_id")
    l = sub.add_parser("list"); l.add_argument("--status", default="")
    args = ap.parse_args(argv)

    svc = LeaveService(load_policy(os.environ.get("LEAVE_POLICY", ROOT / "config" / "policy.yaml")),
                       Store(os.environ.get("LEAVE_DB", ROOT / "data" / "leave.db")))
    if args.cmd == "set-user":
        svc.store.set_user(args.user, args.name,
                           datetime.date.fromisoformat(args.join_date) if args.join_date else None)
        out = {"ok": True}
    elif args.cmd == "balance":
        out = svc.balance(args.user)
    elif args.cmd == "policy":
        out = svc.policy_summary()
    elif args.cmd == "preview":
        out = svc.preview(args.user, args.type, args.start, args.end)
    elif args.cmd == "apply":
        out = svc.record_applied(args.user, args.type, args.start, args.end, args.reason)
    elif args.cmd in ("approve", "reject", "cancel"):
        ok, msg = getattr(svc, args.cmd)(args.user, args.leave_id)
        out = {"ok": ok, "message": msg}
    else:
        out = svc.list_leaves(args.user, args.status)
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
