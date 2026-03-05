import os
import pandas as pd
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Float, Text, text
import docker

# Step 1: Set up a SQL Server instance in Docker
def setup_docker_sql_server():
    client = docker.from_env()
    print("Starting SQL Server in Docker...")
    container = client.containers.run(
        image="mcr.microsoft.com/mssql/server:2019-latest",
        name="sqlserver",
        detach=True,
        ports={"1433/tcp": 1433},
        environment={
            "ACCEPT_EULA": "Y",
            "SA_PASSWORD": "StrongPassword123"
        },
        remove=True
    )
    print("SQL Server container started.")
    return container

# Step 2: Create a SQLAlchemy engine
def create_engine_sql_server():
    server = "localhost,1433"
    database = "master"
    username = "sa"
    password = "StrongPassword123"
    connection_string = f"mssql+pymssql://{username}:{password}@{server}/{database}"
    engine = create_engine(connection_string)
    print("SQLAlchemy engine created.")
    return engine

# Step 3: Read CSV files and insert into database
def load_csv_to_sql(engine, csv_directory):
    metadata = MetaData()
    for csv_file in os.listdir(csv_directory):
        if csv_file.endswith('.csv'):
            table_name = os.path.splitext(csv_file)[0]
            file_path = os.path.join(csv_directory, csv_file)
            print(f"Processing file: {file_path}")

            # Read CSV
            df = pd.read_csv(file_path)

            # Define table schema dynamically based on DataFrame
            columns = []
            for col_name, col_type in zip(df.columns, df.dtypes):
                if col_type == 'int64':
                    columns.append(Column(col_name, Integer))
                elif col_type == 'float64':
                    columns.append(Column(col_name, Float))
                else:
                    columns.append(Column(col_name, String))

            # Create table if not exists
            table = Table(table_name, metadata, *columns, extend_existing=True)
            metadata.create_all(engine)

            # Insert data
            df.to_sql(table_name, engine, if_exists='replace', index=False)
            print(f"Inserted data into table: {table_name}")

def create_dummy_table(engine):
    metadata = MetaData()
    dummy_table = Table(
        'dummy_table', metadata,
        Column('id', Integer, primary_key=True),
        Column('name', String(50)),
        Column('age', Integer)
    )
    metadata.create_all(engine)
    print("Dummy table created.")
    return dummy_table

def insert_dummy_data(engine, table):
    with engine.connect() as connection:
        connection.execute(table.insert(), [
            {'id': 1, 'name': 'Alice', 'age': 25},
            {'id': 2, 'name': 'Bob', 'age': 30},
            {'id': 3, 'name': 'Charlie', 'age': 35}
        ])
        print("Inserted dummy data into the table.")

def select_with_raw_sql(engine):
    with engine.connect() as connection:
        query = text("SELECT * FROM dummy_table WHERE age < :value")
        result = connection.execute(query, value=30)
        print("Selecting data using raw SQL:")
        for row in result:
            print(row)

# Main function
def main():
    # Step 1: Start Docker SQL Server
    #container = setup_docker_sql_server()

    try:
        # Step 2: Wait for SQL Server to initialize
        #import time
        #time.sleep(30)  # Wait for SQL Server to fully start

        # Step 3: Create engine
        engine = create_engine_sql_server()

        # Step 2: Create the dummy table
        #dummy_table = create_dummy_table(engine)
    
        # Step 3: Insert dummy data
        #insert_dummy_data(engine, dummy_table)
    
        # Step 4: Select and print data
        #select_with_raw_sql(engine)

        # Step 4: Load CSV files into SQL Server
        #csv_directory = "./csv_files"  # Replace with your CSV file directory
        #load_csv_to_sql(engine, csv_directory)

    finally:
        # Cleanup
        print("Stopping Docker container...")
        #container.stop()

if __name__ == "__main__":
    main()
