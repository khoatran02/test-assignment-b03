import csv
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from audit_orders import audit_orders
from checkout import price_batch


ROOT = Path(__file__).resolve().parents[1]


def checkout_cli(script, *args, stdin=None):
    return subprocess.run(
        [sys.executable, script, *args],
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        text=True,
    )


class AuditTests(unittest.TestCase):
    def test_supplied_export_reconciles(self):
        clean, excluded, summary = audit_orders(ROOT / "input/orders.csv")
        self.assertEqual(len(clean) + len(excluded), 50)
        self.assertEqual(len({order["order_id"] for order in clean}), 20)
        self.assertEqual(
            Counter(order["reason"] for order in excluded),
            {"DUPLICATE": 5, "STATUS": 22, "MISSING_AMOUNT": 1, "NEGATIVE_AMOUNT": 1, "CURRENCY": 1},
        )
        exclusions = {order["row"]: (order["order_id"], order["reason"]) for order in excluded}
        self.assertEqual(exclusions[17], ("O030", "DUPLICATE"))
        self.assertEqual(exclusions[27], ("O012", "MISSING_AMOUNT"))
        self.assertEqual(exclusions[40], ("O012", "DUPLICATE"))
        self.assertEqual(summary, {
            "valid_orders": 20,
            "revenue_vnd": 9_738_900,
            "revenue_by_customer": {
                "C01": 1_060_000, "C02": 2_470_000, "C03": 1_110_000, "C04": 480_000,
                "C05": 1_170_000, "C06": 1_830_000, "C07": 1_618_900,
            },
        })
        by_order = {order["order_id"]: order["revenue_vnd"] for order in clean}
        self.assertEqual(by_order["O030"], 0)
        self.assertEqual(by_order["O006"], 558_900)

    def test_draft_report_total_bridges_to_corrected_revenue(self):
        with (ROOT / "input/orders.csv").open(newline="", encoding="utf-8") as stream:
            rows = dict(enumerate(csv.DictReader(stream), start=2))

        def raw(row):
            return int(row["amount"] or 0)

        self.assertEqual(len(rows), 50)
        self.assertEqual(len({row["order_id"] for row in rows.values()}), 45)
        self.assertEqual(sum(map(raw, rows.values())), 21_770_146)

        _, excluded, summary = audit_orders(ROOT / "input/orders.csv")
        removed = Counter()
        for row in excluded:
            removed[row["reason"]] += raw(rows[row["row"]])
        self.assertEqual(removed, {"DUPLICATE": 1_020_023, "STATUS": 11_570_000,
                                   "MISSING_AMOUNT": 0, "NEGATIVE_AMOUNT": -100, "CURRENCY": 200})
        excluded_lines = {row["row"] for row in excluded}
        usd = sum(raw(row) for line, row in rows.items()
                  if line not in excluded_lines and row["currency"] == "USD")
        self.assertEqual(usd, 23)
        bridged = 21_770_146 - sum(removed.values()) - usd + usd * 24_300
        self.assertEqual(bridged, summary["revenue_vnd"])

    def test_exclusion_priority_and_zero_revenue_customer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "orders.csv"
            path.write_text(
                "order_id,customer_id,status,amount,currency\n"
                "A,X,PENDING,,EUR\n"
                "A,X,COMPLETED,1,VND\n"
                "B,Y,COMPLETED,,EUR\n"
                "C,Y,COMPLETED,-1,EUR\n"
                "D,Y,COMPLETED,0,USD\n"
                "E,Z,COMPLETED,0,EUR\n",
                encoding="utf-8",
            )
            clean, excluded, summary = audit_orders(path)
        self.assertEqual(clean, [{"order_id": "D", "customer_id": "Y", "revenue_vnd": 0}])
        self.assertEqual(
            [(row["row"], row["reason"]) for row in excluded],
            [(2, "STATUS"), (3, "DUPLICATE"), (4, "MISSING_AMOUNT"),
             (5, "NEGATIVE_AMOUNT"), (7, "CURRENCY")],
        )
        self.assertEqual(summary["revenue_by_customer"], {"Y": 0})

    def test_audit_cli_reproduces_committed_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            result = checkout_cli("audit_orders.py", "input/orders.csv", directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("clean.csv", "excluded.csv", "summary.json"):
                self.assertEqual((Path(directory) / name).read_bytes(), (ROOT / name).read_bytes())

    def test_exported_csv_line_numbers_partition_the_source(self):
        with (ROOT / "input/orders.csv").open(newline="", encoding="utf-8") as stream:
            rows = dict(enumerate(csv.DictReader(stream), start=2))
        with (ROOT / "excluded.csv").open(newline="", encoding="utf-8") as stream:
            excluded = {int(row["row"]): row["order_id"] for row in csv.DictReader(stream)}
        for line, order_id in excluded.items():
            self.assertEqual(order_id, rows[line]["order_id"])
        with (ROOT / "clean.csv").open(newline="", encoding="utf-8") as stream:
            clean_ids = [row["order_id"] for row in csv.DictReader(stream)]
        self.assertEqual(clean_ids, [row["order_id"] for line, row in rows.items() if line not in excluded])


class CheckoutTests(unittest.TestCase):
    def test_v1_discount_and_shipping_boundaries(self):
        # subtotal, voucher, automatic, voucher discount, shipping, total
        cases = [
            (0, True, 0, 0, 30_000, 30_000),
            (460_000, False, 0, 0, 30_000, 490_000),
            (460_001, False, 50_600, 0, 30_000, 439_401),
            (460_010, False, 50_601, 0, 30_000, 439_409),
            (694_999, True, 76_449, 0, 30_000, 648_550),
            (695_000, False, 76_450, 0, 30_000, 648_550),
            (695_000, True, 76_450, 27_800, 30_000, 620_750),
            (727_272, False, 79_999, 0, 30_000, 677_273),
            (727_273, False, 80_000, 0, 30_000, 677_273),
            (727_274, False, 80_000, 0, 30_000, 677_274),
            (989_999, True, 80_000, 68_499, 30_000, 871_500),
            (990_000, True, 80_000, 68_500, 0, 841_500),
            (1_026_666, True, 80_000, 73_999, 0, 872_667),
            (1_026_667, True, 80_000, 74_000, 0, 872_667),
            (1_000_000_000, True, 80_000, 74_000, 0, 999_846_000),
        ]
        orders = []
        expected = []
        for index, (subtotal, voucher, auto, extra, shipping, total) in enumerate(cases):
            orders.append(dict(id=str(index), subtotal=subtotal, shipping=30_000, voucher=voucher))
            expected.append(dict(id=str(index), automatic_discount=auto, voucher_discount=extra,
                                 shipping=shipping, total=total))
        self.assertEqual(price_batch(orders, use_eligible=False), expected)

    def test_v1_accepts_zero_and_max_shipping(self):
        orders = [dict(id=str(value), subtotal=0, shipping=value, voucher=False)
                  for value in (0, 1_000_000_000)]
        results = price_batch(orders, use_eligible=False)
        self.assertEqual([row["shipping"] for row in results], [0, 1_000_000_000])
        self.assertEqual([row["total"] for row in results], [0, 1_000_000_000])

    def test_invalid_fields_in_both_versions(self):
        bad_amounts = [-1, 1_000_000_001, True, False, "1", None, 1.0, 1.25, [], {}]
        cases = {
            "subtotal": bad_amounts, "shipping": bad_amounts,
            "voucher": [0, 1, "true", None, [], {}],
            "eligible": bad_amounts + [900_001],
        }
        valid = dict(id="bad", subtotal=900_000, shipping=30_000, voucher=True, eligible=695_000)
        expected = [{"id": "bad", "error": "INVALID_INPUT"}]
        for use_eligible in (False, True):
            for field, values in cases.items():
                if field == "eligible" and not use_eligible:
                    continue
                missing = {key: value for key, value in valid.items() if key != field}
                self.assertEqual(price_batch([missing], use_eligible=use_eligible), expected)
                for value in values:
                    with self.subTest(use_eligible=use_eligible, field=field, value=value):
                        order = {**valid, field: value}
                        self.assertEqual(price_batch([order], use_eligible=use_eligible), expected)

    def test_v2_eligible_controls_discounts_subtotal_controls_shipping(self):
        cases = [
            (990_000, 0, 0, 0, 0, 990_000),
            (990_000, 460_000, 0, 0, 0, 990_000),
            (990_000, 460_001, 50_600, 0, 0, 939_400),
            (990_000, 694_999, 76_449, 0, 0, 913_551),
            (990_000, 695_000, 76_450, 27_800, 0, 885_750),
            (989_999, 700_003, 77_000, 28_000, 30_000, 914_999),
            (1_100_000, 1_026_666, 80_000, 73_999, 0, 946_001),
            (1_100_000, 1_026_667, 80_000, 74_000, 0, 946_000),
        ]
        orders = []
        expected = []
        for index, (subtotal, eligible, auto, extra, shipping, total) in enumerate(cases):
            orders.append(dict(id=str(index), subtotal=subtotal, eligible=eligible, shipping=30_000, voucher=True))
            expected.append(dict(id=str(index), automatic_discount=auto, voucher_discount=extra,
                                 shipping=shipping, total=total))
        self.assertEqual(price_batch(orders, use_eligible=True), expected)

    def test_v2_matches_v1_when_eligible_equals_subtotal(self):
        subtotals = (0, 1, 459_999, 460_000, 460_001, 694_999, 695_000, 727_272,
                     727_273, 989_999, 990_000, 1_026_666, 1_026_667, 1_000_000_000)
        cases = itertools.product(subtotals, (0, 30_000, 1_000_000_000), (False, True))
        v1 = [dict(id=str(index), subtotal=subtotal, shipping=shipping, voucher=voucher)
              for index, (subtotal, shipping, voucher) in enumerate(cases)]
        v2 = [dict(row, eligible=row["subtotal"]) for row in v1]
        self.assertEqual(price_batch(v1, use_eligible=False), price_batch(v2, use_eligible=True))

    def test_cli_samples_from_file_and_stdin(self):
        for version in ("v1", "v2"):
            filename = f"input/sample_{version}.json"
            expected = json.loads((ROOT / f"results/sample_{version}_output.json").read_text())
            self.assertEqual([row["total"] for row in expected], [30_000, 30_000, 30_001])
            for args, stdin in [((filename,), None), ((), (ROOT / filename).read_text())]:
                result = checkout_cli(f"{version}.py", *args, stdin=stdin)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_cli_preserves_batch_order_after_invalid_items(self):
        valid = dict(id="A", subtotal=460_001, shipping=7, voucher=False, eligible=460_001, extra="ignored")
        orders = [valid, {**valid, "id": "B", "shipping": True}, valid, None,
                  dict(valid, id=12), {**valid, "id": "C", "subtotal": 0, "eligible": 0}]
        expected = [
            dict(id="A", automatic_discount=50_600, voucher_discount=0, shipping=7, total=409_408),
            {"id": "B", "error": "INVALID_INPUT"}, {"id": "A", "error": "INVALID_INPUT"},
            {"id": None, "error": "INVALID_INPUT"}, {"id": 12, "error": "INVALID_INPUT"},
            dict(id="C", automatic_discount=0, voucher_discount=0, shipping=7, total=7),
        ]
        for script in ("v1.py", "v2.py"):
            result = checkout_cli(script, "-", stdin=json.dumps(orders))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected)

    def test_non_array_cli_input_errors(self):
        result = checkout_cli("v1.py", stdin='{"subtotal": 0}')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("expected a JSON array", result.stderr)
