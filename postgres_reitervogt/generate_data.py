"""
Synthetic data generator for the Reiter & Vogt Bau-shaped PostgreSQL database.

Populates schema.sql's dual layer (raw t_-prefixed tables + clean tables/
views) from ONE coherent fabricated dataset, so server_fastapi's
pm_handcrafted.py (process mining, Client A) and Sven_ssbi's ssbi_improvement
(Self-Service BI) both see a consistent story about the same fake company —
without copying any real business data.

Usage: python generate_data.py   (reads DB_* env vars, see bottom of file)
"""
from __future__ import annotations

import os
import random
import time
from datetime import datetime, timedelta, date
from pathlib import Path

import psycopg2

try:
    from faker import Faker
    fake = Faker("de_DE")
except ImportError:
    fake = None

RNG = random.Random(7)  # deterministic so re-runs produce the same demo data


def _company_name() -> str:
    return fake.company() if fake else f"Muster GmbH {RNG.randint(1000, 9999)}"


def _person_name() -> str:
    return fake.name() if fake else f"Mitarbeiter {RNG.randint(1, 999)}"


def _rand_date(start: date, end: date) -> datetime:
    delta_days = (end - start).days
    d = start + timedelta(days=RNG.randint(0, max(delta_days, 0)))
    return datetime.combine(d, datetime.min.time()) + timedelta(hours=RNG.randint(6, 17))


def _maybe(prob: float) -> bool:
    return RNG.random() < prob


CITIES = [
    ("77652", "Offenburg"), ("77694", "Kehl"), ("77704", "Oberkirch"),
    ("77855", "Achern"), ("79098", "Freiburg"), ("76133", "Karlsruhe"),
    ("77933", "Lahr"), ("78050", "Villingen-Schwenningen"),
]
ABSENCE_REASONS = ["Urlaub", "Krank", "Kurzarbeit", "Elternzeit", "Feiertag"]
COST_CENTERS = ["4000 Material", "4100 Lohn", "4200 Fremdleistung", "4300 Fahrzeuge", "4500 Geräte"]


def create_schema(cur) -> None:
    ddl_path = Path(__file__).parent / "schema.sql"
    cur.execute(ddl_path.read_text(encoding="utf-8"))


def already_seeded(cur) -> bool:
    cur.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = 'kunden'"
    )
    return cur.fetchone() is not None


def seed_customers(cur, n: int = 180) -> list[str]:
    kundennrs = []
    for i in range(1, n + 1):
        kundennr = f"K{10000 + i}"
        zip_, city = RNG.choice(CITIES)
        cur.execute(
            "INSERT INTO kunden (kundennr, name, ort, plz, land) VALUES (%s, %s, %s, %s, %s)",
            (kundennr, _company_name(), city, zip_, "D"),
        )
        kundennrs.append(kundennr)
        if _maybe(0.3):
            cur.execute(
                "INSERT INTO ansprech (kundennr, anschrift, anrede, vorname, name, funktion, email) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (kundennr, city, RNG.choice(["Herr", "Frau"]), _person_name().split()[0],
                 _person_name(), RNG.choice(["Geschäftsführer", "Einkauf", "Bauleitung"]),
                 f"kontakt{i}@example-synthetic.invalid"),
            )
    return kundennrs


def _invoice_numbering(seq: int) -> tuple[str, str, str]:
    """Returns (rnummer, schlussnr, typ) following the Reiter & Vogt Bau rule:
    final invoices (Schlussrechnung/Reguläre) get an 'HW-' prefix and count
    toward BI/reporting; partial invoices (Abschlagsrechnung) get a plain
    4-digit number and are excluded by both consumers' filters."""
    if _maybe(0.4):
        typ = RNG.choice(["S", "R"])
        rnummer = f"HW-{2000 + seq}"
        schlussnr = rnummer
    else:
        typ = "A"
        rnummer = str(1000 + (seq % 9000))
        schlussnr = ""
    if _maybe(0.05):
        typ = "X"  # Gutschrift
    return rnummer, schlussnr, typ


def seed_projects_and_invoices(cur, kundennrs: list[str], n_projects: int = 250):
    dokumentnr = 1
    seq = 1
    for p in range(1, n_projects + 1):
        kundennr = RNG.choice(kundennrs)
        objektnr = f"OBJ{3000 + p}"
        anschrift = f"{_person_name()}"

        quote_date = _rand_date(date(2018, 1, 1), date(2026, 5, 1))
        cur.execute(
            "INSERT INTO t_dokumente (dokumentnr, objektnr, kundennr, datei, datum, druckdatum, ausfuehrung) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (dokumentnr, objektnr, kundennr, 4, quote_date, quote_date + timedelta(days=1),
             quote_date + timedelta(days=RNG.randint(3, 20)) if _maybe(0.7) else None),
        )
        dokumentnr += 1

        # ~75% of quotes convert into a real project with labour + an invoice
        if not _maybe(0.75):
            continue

        baustart = quote_date + timedelta(days=RNG.randint(10, 40))
        bauende = baustart + timedelta(days=RNG.randint(3, 60))
        mitarbeiter = f"MA{RNG.randint(1, 40)}"
        cur.execute(
            "INSERT INTO t_lohnvorgang (kundennr, objektnr, mitarbeiter, datum, baustart, bauende) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (kundennr, objektnr, mitarbeiter, baustart, baustart, bauende),
        )
        cur.execute(
            "INSERT INTO lohnvorgang (kundennr, objektnr, mitarbeiter, datum, baustart, bauende, summe, soll) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (kundennr, objektnr, mitarbeiter, baustart, baustart, bauende,
             round(RNG.uniform(500, 15000), 2), round(RNG.uniform(500, 15000), 2)),
        )

        invoice_date = bauende + timedelta(days=RNG.randint(1, 15))
        rnummer, schlussnr, typ = _invoice_numbering(seq)
        seq += 1
        betrag = round(RNG.uniform(800, 45000), 2)
        faellig = invoice_date + timedelta(days=14)
        buchungsda = invoice_date + timedelta(days=RNG.randint(0, 2))
        outcome = RNG.random()
        if outcome < 0.65:
            gezahlt = betrag
            lastpaydate = faellig - timedelta(days=RNG.randint(0, 10))
        elif outcome < 0.85:
            gezahlt = betrag
            lastpaydate = faellig + timedelta(days=RNG.randint(5, 60))
        else:
            gezahlt = round(betrag * RNG.uniform(0, 0.4), 2)
            lastpaydate = None
        mahnstufe = 0 if lastpaydate else RNG.choice([0, 0, 1, 2])
        fibu_flag_raw = "T" if _maybe(0.85) else "F"

        cur.execute(
            "INSERT INTO t_rechnung (rnummer, dokumentnr, kundennr, objektnr, anschrift, typ, datum, "
            "buchungsda, faellig, lastpaydate, betrag, gezahlt, ekwert, mahnstufe, mahnsperre, schlussnr, "
            "fibuuebertragen) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (rnummer, dokumentnr - 1, kundennr, objektnr, anschrift, typ, invoice_date, buchungsda,
             faellig, lastpaydate, betrag, gezahlt, round(betrag * 0.65, 2), mahnstufe,
             mahnstufe >= 2, schlussnr, fibu_flag_raw),
        )
        cur.execute(
            "INSERT INTO rechnung (rnummer, schlussnr, dokumentnr, kundennr, objektnr, typ, datum, faellig, "
            "betrag, gezahlt, ekwert, mahnstufe, mahnsperre, fibuuebertragen) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (rnummer, schlussnr, dokumentnr - 1, kundennr, objektnr, typ, invoice_date, faellig,
             betrag, gezahlt, round(betrag * 0.65, 2), mahnstufe, mahnstufe >= 2, fibu_flag_raw == "T"),
        )
        cur.execute(
            "INSERT INTO rechvorg (rnummer, kundennr, objektnr, lfdnr, vorgangart, typ, datum, betrag, "
            "ekwert, erloeskonto, konto) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (rnummer, kundennr, objektnr, 1, "Rechnungsposition", typ, invoice_date, betrag,
             round(betrag * 0.65, 2), "8400", "1200"),
        )


def seed_suppliers_and_procurement(cur, n_suppliers: int = 60, n_movements: int = 400):
    liefernrs = [f"L{4000 + i}" for i in range(1, n_suppliers + 1)]
    for i, liefernr in enumerate(liefernrs, start=1):
        ilfdnr = f"E{5000 + i}"
        eingangsdatum = _rand_date(date(2018, 1, 1), date(2026, 5, 1))
        faellig = eingangsdatum + timedelta(days=21)
        betrag = round(RNG.uniform(200, 20000), 2)
        paid = _maybe(0.75)
        gezahlt = betrag if paid else round(betrag * RNG.uniform(0, 0.5), 2)
        zahldatum = faellig + timedelta(days=RNG.randint(-5, 20)) if paid else None
        kostenstelle = RNG.choice(COST_CENTERS)

        cur.execute(
            "INSERT INTO t_verbindl (ilfdnr, liefernr, eingangsdatum, faellig, zahldatum, betrag, gezahlt, "
            "kostenstelle) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (ilfdnr, liefernr, eingangsdatum, faellig, zahldatum, betrag, gezahlt, kostenstelle),
        )
        cur.execute(
            "INSERT INTO verbindl (liefernr, eingangsdatum, faellig, zahldatum, betrag, gezahlt, "
            "kostenstelle, fibuubertragen) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (liefernr, eingangsdatum, faellig, zahldatum, betrag, gezahlt, kostenstelle, paid),
        )
        cur.execute(
            "INSERT INTO verbvorg (rnummer, liefernr, lfdnr, typ, art, datum, betrag, konto) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (ilfdnr, liefernr, 1, "R", "Wareneingang", eingangsdatum, betrag, "1600"),
        )

    for i in range(1, n_movements + 1):
        artikelnr = f"ART{RNG.randint(1, 300)}"
        liefernr = RNG.choice(liefernrs)
        movement_date = _rand_date(date(2018, 1, 1), date(2026, 5, 1))
        art = RNG.choice(["R", "R", "R", "0", "1", "4", "8", "9"])
        bestellt = round(RNG.uniform(0, 5000), 2) if _maybe(0.3) else 0
        cur.execute(
            "INSERT INTO t_lagervorgang (artikelnr, datum, art, liefernr, bestellt) VALUES (%s,%s,%s,%s,%s)",
            (artikelnr, movement_date, art, liefernr, bestellt),
        )


def seed_workforce(cur, n_employees: int = 40):
    start_date = date(2024, 1, 1)
    end_date = date(2026, 6, 1)
    n_weeks = (end_date - start_date).days // 7

    for week in range(n_weeks):
        week_start = start_date + timedelta(weeks=week)
        for emp in range(1, n_employees + 1):
            mitarbeiter = f"MA{emp}"
            if _maybe(0.08):
                # Absence week — kundennr overloaded with an absence reason string
                cur.execute(
                    "INSERT INTO t_planung2 (mitarbeiter, datum) VALUES (%s, %s)",
                    (mitarbeiter, week_start),
                )
                cur.execute(
                    "INSERT INTO t_lohnvorgang (kundennr, objektnr, mitarbeiter, datum, baustart, bauende) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (RNG.choice(ABSENCE_REASONS), None, mitarbeiter, week_start, None, None),
                )
                continue
            if _maybe(0.5):
                cur.execute(
                    "INSERT INTO t_planung2 (mitarbeiter, datum) VALUES (%s, %s)",
                    (mitarbeiter, week_start),
                )

    # A handful of construction-team snapshots for v_construction_team
    for i in range(1, 60):
        year = RNG.randint(2023, 2026)
        month = RNG.randint(1, 12)
        team_size = RNG.randint(3, 10)
        team_start = date(year, month, 1)
        team_end = team_start + timedelta(days=RNG.randint(5, 25))
        cur.execute(
            "INSERT INTO team_snapshots (year, month, team_name, object_id, manager, construction_site, "
            "team_start, team_end, team_members, team_size, abscence, sum_credit, sum_used_realtime, "
            "sum_debit, performance, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (year, month, f"Team {i}", f"OBJ{3000 + RNG.randint(1, 250)}", _person_name(),
             RNG.choice([c for _, c in CITIES]), team_start, team_end,
             [f"MA{RNG.randint(1, 40)}" for _ in range(team_size)], team_size,
             RNG.randint(0, 15), round(RNG.uniform(2000, 20000), 2),
             round(RNG.uniform(1500, 19000), 2), round(RNG.uniform(1800, 19500), 2),
             round(RNG.uniform(60, 100), 2), RNG.choice(["PRODUCTIVE", "NOT_PRODUCTIVE"])),
        )


def main():
    host = os.getenv("DB_HOST", "localhost")
    port = int(os.getenv("DB_PORT", "5432"))
    dbname = os.getenv("DB_NAME", "reitervogt_pseudo")
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "postgres")

    con = None
    last_exc = None
    for attempt in range(1, 16):
        try:
            con = psycopg2.connect(host=host, port=port, dbname=dbname, user=user, password=password)
            break
        except Exception as exc:  # noqa: BLE001 - retry on any connect failure
            last_exc = exc
            print(f"Connect attempt {attempt}/15 failed: {exc}")
            time.sleep(4)
    if con is None:
        raise last_exc

    con.autocommit = False
    cur = con.cursor()

    if already_seeded(cur):
        print("Schema already exists — database was already seeded. Skipping.")
        cur.close()
        con.close()
        return

    print("Creating schema...")
    create_schema(cur)
    con.commit()

    print("Seeding customers + contacts...")
    kundennrs = seed_customers(cur)
    con.commit()

    print("Seeding projects, quotes, labour, invoices...")
    seed_projects_and_invoices(cur, kundennrs)
    con.commit()

    print("Seeding suppliers + procurement...")
    seed_suppliers_and_procurement(cur)
    con.commit()

    print("Seeding workforce planning + team snapshots...")
    seed_workforce(cur)
    con.commit()

    cur.close()
    con.close()
    print("Done — Reiter & Vogt Bau synthetic Postgres database populated.")


if __name__ == "__main__":
    main()
