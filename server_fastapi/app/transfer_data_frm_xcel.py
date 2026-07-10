"""
One-off loader: imports the Falkner Haustechnik (Client C) CSV exports into MySQL.

Reads every *.csv in CSV_FOLDER (semicolon-delimited, as exported by the
legacy ERP) and creates one table per file in the `procmine` database,
inferring a MySQL column type per column from the first non-null value.

Connection + path are read from env vars so this runs unmodified both
natively (host=localhost) and inside the docker-compose stack
(host=mysql_server, CSV_FOLDER=/seed-data/Falkner).
"""
import os
import time

import mysql.connector
import pandas as pd

host = os.getenv("MYSQL_HOST", "localhost")
port = int(os.getenv("MYSQL_PORT", "3306"))
user = os.getenv("MYSQL_USER", "root")
password = os.getenv("MYSQL_PASSWORD", "YourPassword")
database = os.getenv("MYSQL_DATABASE", "procmine")

# Path to the folder containing the CSV files (raw/forward-slash so Windows
# backslash sequences like \U, \c are never misparsed as escapes).
csv_folder = os.getenv(
    "CSV_FOLDER",
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "Falkner"),
)


def infer_mysql_type(value):
    try:
        int(value)
        return "INT"
    except ValueError:
        try:
            float(value)
            return "FLOAT"
        except ValueError:
            if len(str(value)) > 125:
                return "TEXT"
            return "VARCHAR(125)"


def _connect(retries: int = 15, delay_s: float = 3.0):
    # mysql:8.0's container performs a temporary init boot before the real
    # server starts listening on TCP; the compose healthcheck can go green
    # a few seconds before that final restart, so retry past early refusals
    # (errno 111 / "Can't connect ... (111)") instead of relying purely on
    # `depends_on: condition: service_healthy`.
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            return mysql.connector.connect(host=host, port=port, user=user, password=password)
        except Exception as exc:  # noqa: BLE001 - retry on any connect failure
            last_exc = exc
            print(f"MySQL connect attempt {attempt}/{retries} failed: {exc}")
            time.sleep(delay_s)
    raise last_exc


def main():
    conn = _connect()
    cursor = conn.cursor()

    cursor.execute(f"CREATE DATABASE IF NOT EXISTS {database}")
    cursor.execute(f"USE {database}")

    csv_files = sorted(f for f in os.listdir(csv_folder) if f.endswith(".csv"))
    if not csv_files:
        print(f"No CSV files found in {csv_folder} — nothing to import.")
        return

    for csv_file in csv_files:
        table_name = os.path.splitext(csv_file)[0]
        print("Table -", csv_file)

        csv_path = os.path.join(csv_folder, csv_file)
        df = pd.read_csv(csv_path, sep=";", index_col=False)

        if df.empty:
            print(f"Skipping empty file: {csv_file}")
            continue

        print("Number of columns -------", len(df.columns))
        data_types = []
        for col in df.columns:
            if df[col].dropna().empty:
                col_type = "INT"
            else:
                first_value = df[col].dropna().iloc[0]
                col_type = infer_mysql_type(first_value)
            data_types.append((col, col_type))

        cursor.execute(f"DROP TABLE IF EXISTS {table_name}")

        # A synthetic auto-increment surrogate key avoids skipping rows when
        # the CSV's natural first column repeats (e.g. modul_invoice_paid_important
        # has multiple installment rows per invoice_id).
        columns_sql = ", ".join(f"`{col}` {col_type}" for col, col_type in data_types)
        create_table_query = (
            f"CREATE TABLE `{table_name}` (id INT AUTO_INCREMENT PRIMARY KEY, {columns_sql})"
        )
        cursor.execute(create_table_query)

        columns_list = ", ".join(f"`{col}`" for col, _ in data_types)
        insert_query = (
            f"INSERT INTO `{table_name}` ({columns_list}) "
            f"VALUES ({', '.join(['%s'] * len(df.columns))})"
        )
        inserted, skipped = 0, 0
        for row in df.itertuples(index=False):
            row_values = tuple(None if pd.isna(val) else val for val in row)
            try:
                cursor.execute(insert_query, row_values)
                inserted += 1
            except Exception as exc:
                skipped += 1
                print(f"  Skipping corrupt row: {exc}")
                continue
        conn.commit()
        print(f"  Inserted {inserted} rows, skipped {skipped}")

    print("Data imported successfully!")

    cursor.close()
    conn.close()


if __name__ == "__main__":
    main()
