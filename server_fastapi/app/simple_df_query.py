import pandas as pd

# Step 1: Save uploaded files and process them
df_inv = pd.DataFrame()
df_paid = pd.DataFrame()
df_project = pd.DataFrame()
df_offer = pd.DataFrame()
df_work = pd.DataFrame()
for file in ['modul_invoice_important.csv', 'modul_invoice_paid_important.csv', 'modul_kostenkontrolle_buchungen_important.csv', 'modul_offer_important.csv', 'modul_project_important.csv']:
    file_path = f"static/{file}"
    if file == "modul_invoice_important.csv":
        df_inv = pd.read_csv(file_path, sep=';') #process_invoice_csv(file_path)
        #invoice = pd.read_csv(file_path, sep=';')
    elif file == "modul_invoice_paid_important.csv":
        df_paid = pd.read_csv(file_path, sep=';') #process_paid_csv(file_path, invoice)
    elif file == "modul_project_important.csv":
        df_project = pd.read_csv(file_path, sep=';') #process_project_csv(file_path)                
    elif file == "modul_offer_important.csv":
        df_offer = pd.read_csv(file_path, sep=';') #process_offer_csv(file_path)  
    elif file == "modul_kostenkontrolle_buchungen_important.csv":
        df_work = pd.read_csv(file_path, sep=';') #process_work_csv(file_path)


df_project_employees = df_work[df_work['projectid'] == 19010]

# Count unique employees
employee_count = df_project_employees['mitarbeiternr'].nunique()
result = employee_count

print("Max emp Amount:", result)