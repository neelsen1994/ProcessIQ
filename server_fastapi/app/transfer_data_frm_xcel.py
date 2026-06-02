import os
import pandas as pd
import mysql.connector

# Database connection details
host = "localhost"
user = "root"
password = "YourPassword"
database = "procmine"

# Path to the folder containing CSV files
csv_folder = "/home/debayansen/projects/kinchi_pm_dbexplore/server_fastapi/app/csv_files"

# Connect to MySQL server
conn = mysql.connector.connect(
    host=host,
    user=user,
    password=password
)
cursor = conn.cursor()

# Function to infer MySQL data type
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

# Step 1: Create 'procmine' database
cursor.execute(f"CREATE DATABASE IF NOT EXISTS {database}")
cursor.execute(f"USE {database}")

# Step 2: Iterate over CSV files and create tables
for csv_file in os.listdir(csv_folder):
    if csv_file.endswith(".csv"):
        print("Table - ", csv_file)
        table_name = os.path.splitext(csv_file)[0]  # Get table name from file name
        
        # Read CSV file
        csv_path = os.path.join(csv_folder, csv_file)
        df = pd.read_csv(csv_path, sep=";", index_col=False)

        # Ensure there is data to infer types
        if df.empty:
            print(f"Skipping empty file: {csv_file}")
            continue

        print("Number of columns -------", len(df.columns))
        # Infer column data types based on the first row of data
        data_types = []
        for col in df.columns:
            print("Cols - ", col)
            if df[col].dropna().empty:  # Check if column is completely empty
                col_type = "INT"  # Assign INT for empty columns
            else:
                first_value = df[col].dropna().iloc[0]
                col_type = infer_mysql_type(first_value)
            data_types.append((col, col_type))

        
        # Build CREATE TABLE query
        create_table_query = f"CREATE TABLE IF NOT EXISTS {table_name} ("
        for i, (col, col_type) in enumerate(data_types):
            if i == 0:
                create_table_query += f"{col} {col_type} PRIMARY KEY, "
            else:
                create_table_query += f"{col} {col_type}, "
        create_table_query = create_table_query.rstrip(", ") + ")"
        
        # Create table
        cursor.execute(create_table_query)
        
        # Insert data
        insert_query = f"INSERT INTO {table_name} ({', '.join(df.columns)}) VALUES ({', '.join(['%s'] * len(df.columns))})"
        #print(insert_query)
        for row in df.itertuples(index=False):
            row_values = tuple(None if pd.isna(val) else val for val in row)
            print("Row inserted - ", row)
            try:
                cursor.execute(insert_query, row_values)
            except Exception as e:
                print("-----------------------------Skipping entering a row because the row is corrupt!! -----------------")
                continue
        conn.commit()

print("Data imported successfully!")

# Close the connection
cursor.close()
conn.close()