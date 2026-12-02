"""Reconcile the B03 order export and write the corrected report files."""

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path


VND_PER_UNIT = {"VND": 1, "USD": 24_300}
ORDER_FIELDS = {"order_id", "customer_id", "status", "amount", "currency"}


def audit_orders(source):
    clean = []
    excluded = []
    revenue_by_customer = defaultdict(int)
    seen = set()

    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not ORDER_FIELDS.issubset(reader.fieldnames or ()):
            raise ValueError("CSV header is missing required fields")

        for order in reader:
            line_number = reader.line_num
            order_id = order["order_id"]
            if not order_id or None in order:
                raise ValueError(f"Malformed CSV record on line {line_number}")

            if order_id in seen:
                reason = "DUPLICATE"
            elif order["status"] != "COMPLETED":
                reason = "STATUS"
            else:
                amount = (order["amount"] or "").strip()
                if not amount:
                    reason = "MISSING_AMOUNT"
                elif not re.fullmatch(r"[+-]?[0-9]+", amount):
                    raise ValueError(f"Expected an integer amount on line {line_number}")
                elif int(amount) < 0:
                    reason = "NEGATIVE_AMOUNT"
                elif order["currency"] not in VND_PER_UNIT:
                    reason = "CURRENCY"
                else:
                    reason = None
            seen.add(order_id)

            if reason:
                excluded.append({"row": line_number, "order_id": order_id, "reason": reason})
                continue

            customer_id = order["customer_id"]
            if not customer_id:
                raise ValueError(f"Missing customer_id on line {line_number}")
            revenue = int(amount) * VND_PER_UNIT[order["currency"]]
            clean.append({"order_id": order_id, "customer_id": customer_id, "revenue_vnd": revenue})
            revenue_by_customer[customer_id] += revenue

    summary = {
        "valid_orders": len(clean),
        "revenue_vnd": sum(revenue_by_customer.values()),
        "revenue_by_customer": dict(sorted(revenue_by_customer.items())),
    }
    return clean, excluded, summary


def write_csv(path, fieldnames, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args()

    try:
        clean, excluded, summary = audit_orders(args.source)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_csv(args.output_dir / "clean.csv", ("order_id", "customer_id", "revenue_vnd"), clean)
        write_csv(args.output_dir / "excluded.csv", ("row", "order_id", "reason"), excluded)
        (args.output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
