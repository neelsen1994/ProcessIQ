import mysql.connector

# Connect to MySQL
conn = mysql.connector.connect(
    host="localhost",
    user="root",
    password="YourPassword"
)
cursor = conn.cursor()

# Create database and table
cursor.execute("CREATE DATABASE IF NOT EXISTS testdb")
cursor.execute("USE testdb")
cursor.execute("""
CREATE TABLE IF NOT EXISTS TestTable (
    ID INT PRIMARY KEY,
    Name VARCHAR(50),
    Age INT
)
""")

# Insert data
cursor.execute("INSERT INTO TestTable (ID, Name, Age) VALUES (%s, %s, %s)", (1, 'Alice', 25))
cursor.execute("INSERT INTO TestTable (ID, Name, Age) VALUES (%s, %s, %s)", (2, 'Bob', 30))
conn.commit()

# Query data
cursor.execute("SELECT * FROM TestTable")
rows = cursor.fetchall()
for row in rows:
    print(row)

# Close the connection
cursor.close()
conn.close()

