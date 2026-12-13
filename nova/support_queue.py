"""Private operator CLI. Run only in the authorised service shell. Never mount as a web route."""
import argparse
import json
import re

from sqlalchemy import case, func, select

from .db import ProductEvent, SessionLocal, SupportCase
from .support_cases import STATES, change, read_body, record, stamp, summary


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="cmd", required=True)
    view = actions.add_parser("list", help="References only, oldest urgent requests first")
    view.add_argument("--status", choices=STATES)
    view.add_argument("--category", choices=["Billing", "Product", "Account", "Connections", "Other"])
    view.add_argument("--offset", type=int, default=0)
    view.add_argument("--mail", choices=["sent", "queued", "sending", "uncertain"])
    actions.add_parser("summary")
    for key in ("read", "set"):
        command = actions.add_parser(key)
        command.add_argument("reference")
        command.add_argument("--operator", required=True, help="Staff alias, no email addresses")
        if key == "read":
            command.add_argument("--reason", choices=("delivery", "investigation", "follow-up"), required=True)
        else:
            command.add_argument("status", choices=STATES)
    args = parser.parse_args(argv)
    with SessionLocal() as db:
        if args.cmd == "summary":
            votes = db.execute(select(ProductEvent.kind, func.count()).where(
                ProductEvent.key.like("guide-%")).group_by(ProductEvent.kind)).all()
            return {**summary(db), "guide_ratings": dict(votes)}
        if args.cmd == "list":
            query = select(SupportCase).where(SupportCase.status == args.status if args.status else SupportCase.status != "Resolved")
            if args.mail:
                query = query.where(SupportCase.delivery == args.mail)
            if args.category:
                query = query.where(SupportCase.category == args.category)
            query = query.order_by(case({"Urgent": 0, "High": 1}, value=SupportCase.priority, else_=2),
                                   SupportCase.updated_at, SupportCase.reference).offset(max(0, args.offset)).limit(50)
            return [dict(reference=r.reference, status=r.status, priority=r.priority,
                         category=r.category, mail=r.delivery, updated=stamp(r.updated_at))
                    for r in db.scalars(query)]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", args.operator):
            parser.error("Use a short staff alias")
        row = db.scalar(select(SupportCase).where(SupportCase.reference == args.reference).with_for_update())
        if not row:
            parser.error("Request unavailable")
        if args.cmd == "read":
            record(row, f"operator {args.operator} read for {args.reason}")
            db.commit()
            body = read_body(row)
            return {"reference": row.reference, "status": row.status, "mail": row.delivery,
                    "events": json.loads(row.events), "untrusted_customer_data": body or "Text expired"}
        change(row, args.status, "operator " + args.operator)
        db.commit()
        return {"reference": row.reference, "status": row.status, "email_sent": False}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=True, indent=2))
