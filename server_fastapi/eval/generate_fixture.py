"""Deterministically generate a synthetic Client C-shaped RECHNUNG fixture.

This is NOT real customer data — it is fabricated (seeded RNG) so the eval
harness can run in CI without touching GDPR-protected invoice data. Column
names mirror the real schema of Client C's invoice BI service (RNUMMER,
KUNDENNR, BETRAG, netto, paid_amount, invoice_date, BUCHUNGSDA,
difference_FAELLIG_LASTPAYDATE) so gold SQL written against this fixture is
representative of the real table.

Run directly to regenerate fixtures/rechnung_fixture.csv:
    python eval/generate_fixture.py
"""
from __future__ import annotations

import csv
import datetime
import random
from pathlib import Path

SEED = 42
CUSTOMERS = ["K1001", "K1002", "K1003", "K1004", "K1005"]
YEARS = (2023, 2024)
VAT_RATE = 1.19

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "rechnung_fixture.csv"


def generate_rows() -> list[dict]:
    rng = random.Random(SEED)
    rows = []
    rnr = 5000
    for year in YEARS:
        for month in range(1, 13):
            for _ in range(rng.randint(1, 3)):
                rnr += 1
                cust = rng.choice(CUSTOMERS)
                netto = round(rng.uniform(200, 4000), 2)
                betrag = round(netto * VAT_RATE, 2)
                invoice_date = datetime.date(year, month, rng.randint(1, 28))
                paid_in_full = rng.random() < 0.7
                if paid_in_full:
                    paid_amount = betrag
                    pay_delay = rng.randint(-10, 20)  # negative = paid early
                else:
                    paid_amount = round(betrag * rng.uniform(0, 0.6), 2)
                    pay_delay = rng.randint(-45, -1)  # overdue
                booking_date = invoice_date - datetime.timedelta(days=rng.randint(0, 3))
                rows.append(
                    {
                        "RNUMMER": f"R{rnr}",
                        "KUNDENNR": cust,
                        "BETRAG": betrag,
                        "netto": netto,
                        "paid_amount": paid_amount,
                        "invoice_date": invoice_date.isoformat(),
                        "BUCHUNGSDA": booking_date.isoformat(),
                        "difference_FAELLIG_LASTPAYDATE": pay_delay,
                    }
                )
    return rows


def main() -> None:
    rows = generate_rows()
    FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(FIXTURE_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Generated {len(rows)} synthetic invoice rows -> {FIXTURE_PATH}")


if __name__ == "__main__":
    main()
