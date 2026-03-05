############################################################################################################
# This script reads the output from inspect_tables_output.json, which contains information about the tables in the database,
# and generates a summary of each table's likely purpose based on its name, columns, and sample data.
# The summaries are written to table_summaries.txt. This is a heuristic approach to quickly understand the contents of 
# the database without detailed inspection of each table.
############################################################################################################
import json
import re

# use utf-8-sig to tolerate BOM or different utf-8 markers
    # robustly detect encoding: try utf-8, utf-8-sig, cp1252, latin-1
with open('inspect_tables_output.json', 'rb') as f:
    b = f.read()
data = None
for enc in ('utf-8', 'utf-8-sig', 'utf-16', 'utf-16-le', 'cp1252', 'latin-1'):
    try:
        s = b.decode(enc)
        data = json.loads(s)
        break
    except Exception:
        data = None
        continue
if data is None:
    raise SystemExit('Failed to decode inspect_tables_output.json with common encodings')

# Simple heuristics for German table names/columns
KEYWORDS = [
    ('ad','Address / customer records'),
    ('adnr','Address id / customer id'),
    ('adstamm','Customer master records'),
    ('artikel','Articles / product catalog'),
    ('personal','Employees / personnel'),
    ('zeiterfassung','Time tracking / timesheet entries'),
    ('textkopf','Document headers / texts'),
    ('zahlung','Payments / payment runs'),
    ('wart','Maintenance / service contracts'),
    ('kd','Customer / client (KD)'),
    ('projekt','Projects / project numbers'),
    ('rg','Invoice / billing records'),
    ('mahn','Dunning / reminders'),
    ('bank','Bank accounts / bank data'),
    ('kostenstelle','Cost centers'),
    ('katalog','Catalogs / suppliers'),
    ('preis','Prices / bids'),
    ('gruppe','Groups / categories'),
    ('user','User settings / permissions'),
    ('zugang','Access'),
    ('anschrift','Address'),
    ('anlagen','Installations / assets'),
    ('auftrags','Orders / order items'),
    ('einrg','Incoming invoices'),
    ('eingang','Incoming payments/invoices'),
    ('konto','Account'),
]


def explain(table_name, columns, sample):
    name = table_name.lower()
    for k, desc in KEYWORDS:
        if k in name:
            return desc
    # fallback by inspecting columns
    colset = ' '.join(c.lower() for c in columns)
    if 'name' in colset and ('adnr' in colset or 'adress' in name or 'adress' in colset):
        return 'Address / customer master'
    if 'textnr' in colset or 'text' in name:
        return 'Text/document templates or text items'
    if 'lfdnr' in colset and 'datum' in colset:
        return 'Log or time-based records'
    if 'konto' in colset or 'blz' in colset or 'iban' in colset:
        return 'Bank / account data'
    if 'projekt' in colset or 'projektnr' in colset:
        return 'Projects'
    if 'preis' in colset or 'bieter' in colset:
        return 'Pricing / bids'
    if 'artikel' in colset or 'artnr' in colset:
        return 'Product items / catalog'
    return 'Miscellaneous / configuration or reference data'

out_lines = []
for t in data:
    tbl = t.get('table')
    cols = t.get('columns', [])
    sample = t.get('sample')
    desc = explain(tbl, cols, sample)
    out_lines.append(f"{tbl}: {desc}")

with open('table_summaries.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(out_lines))

print('Wrote', len(out_lines), 'summaries to table_summaries.txt')
