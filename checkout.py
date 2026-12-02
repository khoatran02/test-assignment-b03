"""Shared checkout rules and JSON batch handling for v1 and v2."""

import argparse
import json
import sys
from pathlib import Path


MAX_INPUT = 1_000_000_000
AUTOMATIC_THRESHOLD = 460_000
AUTOMATIC_RATE = 11
AUTOMATIC_LIMIT = 80_000
VOUCHER_THRESHOLD = 695_000
VOUCHER_LIMIT = 74_000
TOTAL_DISCOUNT_RATE = 15
FREE_SHIPPING_THRESHOLD = 990_000


def is_bounded_int(value, upper):
    return type(value) is int and 0 <= value <= upper


def price_order(order, *, use_eligible):
    if not isinstance(order, dict):
        return {"id": None, "error": "INVALID_INPUT"}

    order_id = order.get("id")
    subtotal = order.get("subtotal")
    shipping = order.get("shipping")
    voucher = order.get("voucher")
    if not isinstance(order_id, str):
        # Echo the caller's id back unchanged so the error can still be matched.
        return {"id": order_id, "error": "INVALID_INPUT"}

    if (
        not is_bounded_int(subtotal, MAX_INPUT)
        or not is_bounded_int(shipping, MAX_INPUT)
        or type(voucher) is not bool
    ):
        return {"id": order_id, "error": "INVALID_INPUT"}

    basis = order.get("eligible") if use_eligible else subtotal
    if not is_bounded_int(basis, subtotal):
        return {"id": order_id, "error": "INVALID_INPUT"}

    automatic_discount = 0
    if basis > AUTOMATIC_THRESHOLD:
        automatic_discount = min(basis * AUTOMATIC_RATE // 100, AUTOMATIC_LIMIT)

    voucher_discount = 0
    if voucher and basis >= VOUCHER_THRESHOLD:
        combined_limit = basis * TOTAL_DISCOUNT_RATE // 100
        voucher_discount = min(VOUCHER_LIMIT, combined_limit - automatic_discount)

    if subtotal >= FREE_SHIPPING_THRESHOLD:
        shipping = 0

    return {
        "id": order_id,
        "automatic_discount": automatic_discount,
        "voucher_discount": voucher_discount,
        "shipping": shipping,
        "total": subtotal - automatic_discount - voucher_discount + shipping,
    }


def price_batch(orders, *, use_eligible):
    results = []
    seen = set()
    for order in orders:
        order_id = order.get("id") if isinstance(order, dict) else None
        if isinstance(order_id, str):
            if order_id in seen:
                results.append({"id": order_id, "error": "INVALID_INPUT"})
                continue
            seen.add(order_id)
        results.append(price_order(order, use_eligible=use_eligible))
    return results


def main(*, use_eligible):
    parser = argparse.ArgumentParser(description="Price a JSON array of B03 orders.")
    parser.add_argument("input", nargs="?", help="JSON file path, or - for stdin (default)")
    args = parser.parse_args()

    try:
        if args.input in (None, "-"):
            orders = json.load(sys.stdin)
        else:
            with Path(args.input).open(encoding="utf-8") as stream:
                orders = json.load(stream)
        if not isinstance(orders, list):
            raise ValueError("expected a JSON array")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")

    json.dump(price_batch(orders, use_eligible=use_eligible), sys.stdout, indent=2)
    sys.stdout.write("\n")
