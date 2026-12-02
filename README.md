# Test Assignment B03

B03 covers three tasks. The order audit corrects the draft revenue report. Checkout v1 implements the original pricing rules, and checkout v2 adapts the same logic to discount only eligible products.

The audit found **20 valid orders and ₫9,738,900 in revenue**. Customer C02 had the highest revenue at ₫2,470,000. All 13 automated tests passed.

## Run the solution

Run these commands from the repository root with Python 3.10 or newer. The scripts use the Python standard library.

```sh
python3 audit_orders.py input/orders.csv
python3 v1.py input/sample_v1.json
python3 v2.py < input/sample_v2.json
python3 -m unittest discover -s tests -v
```

The audit writes [clean.csv](clean.csv), [excluded.csv](excluded.csv), and [summary.json](summary.json) to the current directory. Pass an output directory as the second argument to regenerate the files elsewhere. Both checkout scripts accept a JSON file path or read from stdin when the path is omitted or is `-`. They write one JSON result array to stdout.

## Part 1 · Review and reconcile the order data

### Problem and approach

The [draft report](input/report.txt) counted 50 data rows and summed the `amount` column to 21,770,146. The count describes the raw export. The sum combines duplicate and non-completed orders, a negative amount, and values in multiple currencies. It therefore needs to be recalculated from the eligible rows in VND.

[`audit_orders.py`](audit_orders.py) reads the CSV in source order, with the header on line 1. It remembers each order ID as soon as it appears, including IDs whose first row fails another check. For each row, the audit uses the first applicable outcome. The table below gives the exact order of the checks.

```mermaid
flowchart TD
    source["orders.csv"] --> row["Read next row in source order"]
    row --> duplicate{"Order ID already seen?"}
    duplicate -->|"Yes, DUPLICATE"| reject["Record line, order ID, and reason"]
    duplicate -->|No| reserve["Reserve first occurrence of order ID"]
    reserve --> checks{"Does the row pass the checks below?"}
    checks -->|"No, first failing rule"| reject
    reject --> excluded["excluded.csv"]
    checks -->|Yes| convert["Convert accepted amount to VND"]
    convert --> clean["clean.csv"]
    convert --> aggregate["Count orders and sum revenue by customer"]
    aggregate --> summary["summary.json"]
```

| Priority | Condition | Reason | Rows |
| ---: | --- | --- | ---: |
| 1 | An earlier row already used this order ID | `DUPLICATE` | 5 |
| 2 | Status differs from `COMPLETED` | `STATUS` | 22 |
| 3 | Amount is missing | `MISSING_AMOUNT` | 1 |
| 4 | Amount is negative | `NEGATIVE_AMOUNT` | 1 |
| 5 | Currency is outside VND and USD | `CURRENCY` | 1 |
| — | Passes every check | Included | 20 |

Each rejected row records its source line, order ID, and reason. Each accepted row records its order ID, customer ID, and revenue in VND. The audit keeps an amount of zero, multiplies accepted USD amounts by 24,300, and aggregates the accepted rows by customer. Every customer with an accepted order appears in the summary, including customers whose accepted revenue is zero.

### What the draft report got wrong

1. **It counts rows, not orders.** The 50 data rows hold 45 distinct order IDs, and only 20 of those are valid completed orders.
2. **Its revenue sums rows that do not belong together.** The bridge below takes the draft figure to the corrected revenue. Every amount is the raw `amount` value the draft added.

| Step | VND |
| --- | ---: |
| Draft: raw sum of the `amount` column | 21,770,146 |
| Remove the 5 duplicate rows | −1,020,023 |
| Remove the 22 rows whose status is not `COMPLETED` | −11,570,000 |
| Remove the missing amount (O012, line 27) | 0 |
| Remove the negative amount (O018, line 22) | +100 |
| Remove the unsupported EUR amount (O024, 200 EUR added as ₫200) | −200 |
| Convert USD 23 (O006, added as ₫23) at 24,300 | −23 + 558,900 |
| **Corrected revenue** | **9,738,900** |

3. **Its conclusion does not follow from the data.** The export contains revenue only, with no cost, margin, discount or return data, so it cannot show which customer is most profitable. Even a correct profit ranking would not justify giving the whole promotion budget to one customer. That decision needs evidence that the incentive changes the customer's behaviour, and it concentrates the budget's risk on a single account.

C02 ranks first under both methods, but its corrected revenue is ₫2,470,000, not the ₫3,880,000 that a raw sum credits to it. A test reproduces this bridge from the source CSV.

### Results and business interpretation

| Customer | Revenue (VND) |
| --- | ---: |
| C01 | 1,060,000 |
| **C02** | **2,470,000** |
| C03 | 1,110,000 |
| C04 | 480,000 |
| C05 | 1,170,000 |
| C06 | 1,830,000 |
| C07 | 1,618,900 |
| **Total** | **9,738,900** |

Profit requires net sales after applicable discounts, taxes, and refunds, along with cost of goods, fulfillment, payment fees, and other attributable costs. Promotion allocation also requires the budget objective, constraints, customer eligibility, and an estimate of incremental contribution after the incentive cost. A randomized holdout can measure that increment. The supplied data supports a revenue ranking, while the draft's proposal to give C02 the entire budget requires those additional inputs.

### Validation

1. **Reconcile row counts and source evidence.** The 20 accepted and 30 excluded rows account for all 50 data rows. The tests match each excluded line number and order ID back to the input and compare the remaining source IDs with the clean export.
2. **Spot-check precedence and money conversion.** O030 contributes ₫0 on its first occurrence and is marked `DUPLICATE` at line 17. O012 is `MISSING_AMOUNT` at line 27, then `DUPLICATE` at line 40. O006 contributes USD 23 × 24,300 = ₫558,900 once. A separate test fixture makes multiple reasons apply to the same row and verifies the specified priority.
3. **Cross-check totals independently.** A SQLite query over the original CSV assigns each order its occurrence number by source line, classifies rows in precedence order, and aggregates the accepted rows. It reproduces the five exclusion counts and all seven customer totals. The 19 accepted VND orders total ₫9,180,000, and the accepted USD order brings the total to ₫9,738,900.
4. **Regenerate the deliverables.** An integration test runs the audit CLI in a temporary location and compares all three outputs byte for byte with the committed files.

<details>
<summary>Reproduce the independent SQLite check</summary>

Run this from the repository root. It reads the supplied fixture directly and uses SQLite window functions over the original row positions. Its integer cast is appropriate for this fixture, whose populated amounts are plain integers.

```sh
python3 - <<'PY'
import csv
import sqlite3

db = sqlite3.connect(':memory:')
db.execute('CREATE TABLE orders (line, id, customer, status, amount, currency)')
with open('input/orders.csv', encoding='utf-8', newline='') as source:
    rows = csv.DictReader(source)
    db.executemany('INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)', (
        (line, row['order_id'], row['customer_id'], row['status'],
         row['amount'], row['currency'])
        for line, row in enumerate(rows, start=2)
    ))

query = '''
WITH ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY line) AS occurrence
    FROM orders
), classified AS (
    SELECT *, CASE
        WHEN occurrence > 1 THEN 'DUPLICATE'
        WHEN status <> 'COMPLETED' THEN 'STATUS'
        WHEN TRIM(amount) = '' THEN 'MISSING_AMOUNT'
        WHEN CAST(amount AS INTEGER) < 0 THEN 'NEGATIVE_AMOUNT'
        WHEN currency NOT IN ('VND', 'USD') THEN 'CURRENCY'
        ELSE 'VALID'
    END AS outcome
    FROM ranked
)
SELECT outcome,
       CASE WHEN outcome = 'VALID' THEN customer END AS accepted_customer,
       COUNT(*) AS row_count,
       SUM(CASE WHEN outcome = 'VALID' THEN CAST(amount AS INTEGER) *
           CASE currency WHEN 'USD' THEN 24300 ELSE 1 END END) AS revenue_vnd
FROM classified
GROUP BY outcome, accepted_customer
ORDER BY outcome, accepted_customer
'''
for row in db.execute(query):
    print(row)
PY
```

</details>

## Part 2 · Implement checkout v1

### Problem and approach

The supplied starter applied a blanket discount to subtotal plus shipping. V1 calculates each discount on `subtotal`, validates each order independently, and applies the shipping rule using the original subtotal. The diagram also shows where v2 supplies its discount basis.

```mermaid
flowchart TD
    input["Read orders from JSON file or stdin"] --> common{"Does the item pass common validation?"}
    common -->|No| invalid["Return ID and INVALID_INPUT"]
    common -->|Yes| version{"Which checkout version?"}
    version -->|V1| subtotal["Use subtotal as the discount basis"]
    version -->|V2| eligibleCheck{"Is eligible an integer from zero to subtotal?"}
    eligibleCheck -->|No| invalid
    eligibleCheck -->|Yes| eligible["Use eligible as the discount basis"]
    subtotal --> auto["Calculate automatic discount"]
    eligible --> auto
    auto --> voucher["Calculate voucher within the combined cap"]
    voucher --> shipping["Apply free shipping rule to original subtotal"]
    shipping --> result["Calculate total and return pricing fields"]
    invalid --> output["Collect results in input order"]
    result --> output
    output --> json["Write JSON result array"]
```

1. Validate `subtotal` and `shipping` as integers from 0 through 1,000,000,000 and require a Boolean `voucher`. An invalid order returns its ID and `INVALID_INPUT`. Other orders still run in input order.
2. Calculate the automatic discount only if the basis is greater than ₫460,000. Use `min(basis * 11 // 100, 80000)` to round down and enforce the cap.
3. If `voucher` is true and the basis is at least ₫695,000, calculate the 15% ceiling with `basis * 15 // 100`. Award the smaller of ₫74,000 and the difference between that ceiling and the automatic discount.
4. Use zero shipping if the original subtotal is at least ₫990,000. Compute `total = subtotal - automatic_discount - voucher_discount + shipping` with the resulting shipping charge.

### Validation

The unit tests compare the calculated discount, shipping, and total with explicit expected values. Representative boundaries are shown below. The requested shipping fee is ₫30,000 in these cases.

| Rule tested | Inputs | Expected result |
| --- | --- | --- |
| Strict automatic threshold and floor | Subtotals ₫460,000 and ₫460,001 | Automatic discount ₫0 and ₫50,600 |
| Automatic discount cap | Subtotals ₫727,272, ₫727,273, and ₫727,274 | Automatic discount ₫79,999, ₫80,000, and ₫80,000 |
| Inclusive voucher threshold | Subtotals ₫694,999 and ₫695,000, voucher on | Voucher discount ₫0 and ₫27,800 |
| Voucher flag | Subtotal ₫695,000, voucher off | Voucher discount ₫0 |
| Combined ceiling and maximum voucher | Subtotals ₫1,026,666 and ₫1,026,667, voucher on | Voucher discount ₫73,999 and ₫74,000 |
| Inclusive free shipping threshold | Subtotals ₫989,999 and ₫990,000 | Shipping ₫30,000 and ₫0 |

Validation tests cover missing fields, negative and oversized numbers, Boolean values in monetary fields, strings, nulls, and decimal numbers. CLI tests send valid and invalid orders in the same batch and check that every item produces a response in the original order. Both file input and stdin are exercised.

## Part 3 · Adapt checkout to eligible products

### What changed

[`v1.py`](v1.py) and [`v2.py`](v2.py) use the same calculation in [`checkout.py`](checkout.py). V2 adds one required input, `eligible`, which must be an integer from zero through `subtotal`. It uses `eligible` for the automatic discount threshold and amount, the voucher threshold, and the combined ceiling. The full `subtotal` still determines free shipping and is the starting point for the payable total.

For a subtotal of ₫990,000, a shipping fee of ₫30,000, and `voucher=true`, compare v1 with v2 when `eligible=695000`.

| Calculation | V1 | V2 |
| --- | ---: | ---: |
| Discount basis | ₫990,000 | ₫695,000 |
| Automatic discount | ₫80,000 | ₫76,450 |
| Combined ceiling | ₫148,500 | ₫104,250 |
| Voucher discount | ₫68,500 | ₫27,800 |
| Shipping charged | ₫0 | ₫0 |
| **Payable total** | **₫841,500** | **₫885,750** |

### Validation

- **Separate discount eligibility from shipping.** A subtotal of ₫990,000 with zero eligible spend gets no discounts and still gets free shipping. With eligible spend of ₫695,000, v2 applies both discounts and caps their sum at ₫104,250. Additional cases check the eligible thresholds, the maximum voucher amount, and shipping just below ₫990,000.
- **Validate the new field.** Tests reject a missing `eligible`, a value above `subtotal`, negatives, Booleans, strings, nulls, and decimals. Boundary cases include `eligible=0` and `eligible=subtotal`.
- **Check v1 compatibility.** The regression test compares the entire result from v1 and v2 with `eligible=subtotal` across 84 combinations of 14 subtotal values, three shipping fees, and both voucher states. All compared outputs match.

## Recorded results and assumptions

- The actual [v1 sample output](results/sample_v1_output.json) and [v2 sample output](results/sample_v2_output.json) both show payable totals of ₫30,000, ₫30,000, and ₫30,001. The supplied samples exercise the interface and zero subtotal. The automated tests exercise the discount boundaries and invalid orders.
- The [automated test log](results/test_run.txt) records 13 passing tests. See the [test source](tests/test_assignment.py) for fixtures and expected outputs.
- The supplied CSV uses one physical line per order and exact status and currency codes. The audit trims surrounding whitespace from amounts. An otherwise eligible row with a non-integer amount stops the audit with a line-specific diagnostic because the assignment specifies no exclusion code for that case.
- For a repeated string ID in a checkout batch, the first occurrence reserves it and later occurrences return `INVALID_INPUT`. An item whose `id` is not a string returns `INVALID_INPUT` with that `id` value echoed back unchanged; the `id` is `null` when it is missing or when the item is not a JSON object. A malformed JSON document or a non-array payload causes a nonzero exit and a diagnostic on stderr.
- ChatGPT helped interpret the rules, implement the audit and checkout, write the tests and documentation, and verify the results with the supplied CLI samples, the automated suite, and the independent SQLite check.
- Claude Code reviewed the finished solution against the brief. It recomputed Part 1 independently and compared v1 and v2 with a separate Decimal-based reference on 200,000 random and boundary orders each, with no differences. It then added the draft-report bridge, echoed non-string IDs back in errors, and added the matching test.
