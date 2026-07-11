-- Synthetic "Reiter & Vogt Bau"-shaped PostgreSQL schema.
-- Two naming layers over the same underlying synthetic company data,
-- covering two existing, unmodified consumers:
--   - server_fastapi/app/pm/pm_handcrafted.py (process mining, Client A) —
--     reads the raw `t_`-prefixed tables.
--   - Sven_ssbi/self-service-bi/ssbi_improvement/backend (Self-Service BI) —
--     reads the clean base tables + views below.
-- Both layers are populated from the SAME generated invoices/liabilities
-- (same kundennr/objektnr/rnummer) by generate_data.py, so the two apps
-- tell a consistent story about one fabricated company.

-- ─── Raw layer (pm_handcrafted.py) ─────────────────────────────────────────

CREATE TABLE t_rechnung (
    rnummer         TEXT PRIMARY KEY,
    dokumentnr      INTEGER,
    kundennr        TEXT,
    objektnr        TEXT,
    anschrift       TEXT,
    typ             CHAR(1),
    datum           TIMESTAMP,
    buchungsda      TIMESTAMP,
    faellig         TIMESTAMP,
    lastpaydate     TIMESTAMP,
    betrag          NUMERIC(12,2),
    gezahlt         NUMERIC(12,2),
    ekwert          NUMERIC(12,2),
    mahnstufe       INTEGER,
    mahnsperre      BOOLEAN,
    schlussnr       TEXT,
    fibuuebertragen CHAR(1)
);

CREATE TABLE t_dokumente (
    dokumentnr  INTEGER PRIMARY KEY,
    objektnr    TEXT,
    kundennr    TEXT,
    datei       INTEGER,  -- 4 = Angebot/quote
    datum       TIMESTAMP,
    druckdatum  TIMESTAMP,
    ausfuehrung TIMESTAMP
);

CREATE TABLE t_lohnvorgang (
    id          SERIAL PRIMARY KEY,
    kundennr    TEXT,  -- overloaded: sometimes an absence-reason string (Urlaub/Krank/...)
    objektnr    TEXT,
    mitarbeiter TEXT,
    datum       TIMESTAMP,
    baustart    TIMESTAMP,
    bauende     TIMESTAMP
);

CREATE TABLE t_verbindl (
    ilfdnr      TEXT PRIMARY KEY,
    liefernr    TEXT,
    eingangsdatum TIMESTAMP,
    faellig     TIMESTAMP,
    zahldatum   TIMESTAMP,
    betrag      NUMERIC(12,2),
    gezahlt     NUMERIC(12,2),
    kostenstelle TEXT
);

CREATE TABLE t_planung2 (
    mitarbeiter TEXT,
    datum       TIMESTAMP
);

CREATE TABLE t_lagervorgang (
    id          SERIAL PRIMARY KEY,
    artikelnr   TEXT,
    datum       TIMESTAMP,
    art         CHAR(1),  -- R=Wareneingang, 0=Korrektur, 1=Umlagerung, 4=Rücklieferung, 8=Inventur, 9=Abschreibung
    liefernr    TEXT,
    bestellt    NUMERIC(12,2)
);

-- ─── Clean layer (ssbi_improvement) ────────────────────────────────────────

CREATE TABLE kunden (
    id          SERIAL PRIMARY KEY,
    kundennr    TEXT UNIQUE,
    name        TEXT,
    ort         TEXT,
    plz         TEXT,
    land        CHAR(1)
);

CREATE TABLE ansprech (
    id          SERIAL PRIMARY KEY,
    kundennr    TEXT REFERENCES kunden(kundennr),
    objektnr    TEXT,
    anschrift   TEXT,
    anrede      TEXT,
    vorname     TEXT,
    name        TEXT,
    funktion    TEXT,
    email       TEXT,
    geburtstag  DATE
);

CREATE TABLE rechnung (
    id              SERIAL PRIMARY KEY,
    rnummer         TEXT,
    schlussnr       TEXT,
    dokumentnr      INTEGER,
    kundennr        TEXT REFERENCES kunden(kundennr),
    objektnr        TEXT,
    typ             CHAR(1),
    datum           TIMESTAMP,
    faellig         TIMESTAMP,
    betrag          NUMERIC(12,2),
    gezahlt         NUMERIC(12,2),
    ekwert          NUMERIC(12,2),
    mahnstufe       INTEGER,
    mahnsperre      BOOLEAN,
    fibuuebertragen BOOLEAN
);

CREATE TABLE verbindl (
    id              SERIAL PRIMARY KEY,
    liefernr        TEXT,
    eingangsdatum   TIMESTAMP,
    faellig         TIMESTAMP,
    zahldatum       TIMESTAMP,
    betrag          NUMERIC(12,2),
    gezahlt         NUMERIC(12,2),
    kostenstelle    TEXT,
    fibuubertragen  BOOLEAN
);

CREATE TABLE lohnvorgang (
    id          SERIAL PRIMARY KEY,
    kundennr    TEXT,
    objektnr    TEXT,
    mitarbeiter TEXT,
    datum       TIMESTAMP,
    baustart    TIMESTAMP,
    bauende     TIMESTAMP,
    summe       NUMERIC(12,2),
    soll        NUMERIC(12,2)
);

CREATE TABLE rechvorg (
    id          SERIAL PRIMARY KEY,
    rnummer     TEXT,
    kundennr    TEXT,
    objektnr    TEXT,
    lfdnr       INTEGER,
    vorgangart  TEXT,
    typ         CHAR(1),
    datum       TIMESTAMP,
    betrag      NUMERIC(12,2),
    ekwert      NUMERIC(12,2),
    erloeskonto TEXT,
    konto       TEXT
);

CREATE TABLE verbvorg (
    id          SERIAL PRIMARY KEY,
    rnummer     TEXT,
    liefernr    TEXT,
    lfdnr       INTEGER,
    typ         CHAR(1),
    art         TEXT,
    datum       TIMESTAMP,
    betrag      NUMERIC(12,2),
    konto       TEXT
);

-- Construction-team snapshots (source of v_construction_team below) — no
-- single obvious base table in either consumer's code, so this is generated
-- directly as the view's materialized shape via a real table + a passthrough
-- view (keeps the "view" vocabulary the BI app expects without inventing a
-- fake normalized schema neither consumer actually needs).
CREATE TABLE team_snapshots (
    team_id             SERIAL PRIMARY KEY,
    year                INTEGER,
    month               INTEGER,
    team_name           TEXT,
    object_id           TEXT,
    manager             TEXT,
    construction_site   TEXT,
    team_start          DATE,
    team_end            DATE,
    team_members        TEXT[],
    team_size           INTEGER,
    abscence            INTEGER,
    sum_credit          NUMERIC(12,2),
    sum_used_realtime   NUMERIC(12,2),
    sum_debit           NUMERIC(12,2),
    performance         NUMERIC(6,2),
    status              TEXT
);

-- ─── Views (reverse-engineered shapes; see instructions research report) ──

CREATE VIEW v_all_customers AS
SELECT
    k.id        AS client_id,
    k.kundennr  AS kundennr,
    k.name      AS name,
    k.ort       AS city,
    k.plz       AS zip,
    k.land      AS country
FROM kunden k
WHERE k.kundennr IS NOT NULL;

CREATE VIEW v_supplier_activity AS
SELECT
    v.liefernr                                    AS supplier_id,
    COUNT(*)                                       AS invoice_count,
    COUNT(*) FILTER (WHERE v.gezahlt < v.betrag)   AS open_invoices,
    SUM(v.betrag)                                  AS total_invoiced,
    SUM(v.gezahlt)                                 AS total_paid,
    SUM(v.betrag - v.gezahlt)                       AS outstanding_amount,
    MIN(v.eingangsdatum)                           AS first_invoice_date,
    MAX(v.eingangsdatum)                           AS last_invoice_date
FROM verbindl v
WHERE v.liefernr IS NOT NULL
GROUP BY v.liefernr;

CREATE VIEW v_all_positions AS
SELECT
    k.id                                            AS client_id,
    r.objektnr                                      AS project_id,
    r.id::text                                      AS position_id,
    r.betrag                                         AS position_cost,
    r.gezahlt                                        AS position_paid,
    (r.betrag - r.gezahlt)                            AS position_outstanding_amount,
    r.datum                                          AS date,
    r.faellig                                        AS due_date,
    CASE WHEN r.faellig IS NOT NULL
         THEN GREATEST(0, EXTRACT(DAY FROM (NOW() - r.faellig))::INTEGER)
         ELSE 0 END                                  AS days_overdue,
    (r.gezahlt >= r.betrag)                           AS is_settled,
    COALESCE(r.mahnsperre, FALSE)                     AS dunning_blocked,
    CASE
        WHEN r.gezahlt >= r.betrag THEN 'PAID'
        WHEN r.faellig IS NULL THEN 'OPEN'
        WHEN r.faellig < NOW() THEN 'OVERDUE'
        ELSE 'OPEN'
    END                                               AS status
FROM rechnung r
JOIN kunden k ON k.kundennr = r.kundennr
WHERE r.objektnr IS NOT NULL;

CREATE VIEW v_construction_team AS
SELECT
    team_id, year, month, team_name, object_id, manager, construction_site,
    team_start, team_end, team_members, team_size, abscence,
    sum_credit, sum_used_realtime, sum_debit, performance, status
FROM team_snapshots;

CREATE VIEW v_cost_center_salary_agg AS
SELECT
    EXTRACT(YEAR FROM l.datum)::INTEGER    AS year,
    EXTRACT(MONTH FROM l.datum)::INTEGER   AS month,
    EXTRACT(QUARTER FROM l.datum)::INTEGER AS quarter,
    COUNT(*)                                AS count,
    SUM(l.summe)                             AS total_sum,
    SUM(l.summe)                             AS paid_sum
FROM lohnvorgang l
WHERE l.datum IS NOT NULL
GROUP BY 1, 2, 3;

CREATE VIEW v_cost_center_liabilities_agg AS
SELECT
    EXTRACT(YEAR FROM v.eingangsdatum)::INTEGER    AS year,
    EXTRACT(MONTH FROM v.eingangsdatum)::INTEGER   AS month,
    EXTRACT(QUARTER FROM v.eingangsdatum)::INTEGER AS quarter,
    COUNT(*)                                        AS count,
    SUM(v.betrag)                                   AS total_sum,
    SUM(v.gezahlt)                                  AS paid_sum,
    v.kostenstelle                                  AS cost_center
FROM verbindl v
WHERE v.eingangsdatum IS NOT NULL
GROUP BY 1, 2, 3, v.kostenstelle;
