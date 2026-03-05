import pandas as pd
import pm4py as pm
from pm4py.objects.log.util import dataframe_utils
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
from pm4py.visualization.heuristics_net import visualizer as hn_visualizer

# ============= STEP 1: Load Excel files =====================

# Make sure the filenames match your actual Excel files
df_lohn = pd.read_excel("../csv_files/LOHNVORGANG.XLS")
df_rechnung = pd.read_excel("../csv_files/RECHNUNG.XLS")
df_rechvorgang = pd.read_excel("../csv_files/RECHVORG.XLS")

# ============= STEP 2: Build unified event log =====================

events = []

# ---- Labor activities (work done)
for _, row in df_lohn.iterrows():
    events.append({
        "case_id": row["OBJEKTNR"],                     # project or case
        "activity": "Work Logged",
        "timestamp": row["DATUM"],
        "resource": row.get("MITARBEITER", None)
    })

# ---- Customer invoices
for _, row in df_rechnung.iterrows():
    events.append({
        "case_id": row["OBJEKTNR"],
        "activity": "Invoice Issued",
        "timestamp": row["DATUM"],
        "resource": "Finance"
    })

# ---- Payments received
for _, row in df_rechnung.iterrows():
    if not pd.isna(row.get("LASTPAYDATE", None)):
        events.append({
            "case_id": row["OBJEKTNR"],
            "activity": "Payment Received",
            "timestamp": row["LASTPAYDATE"],
            "resource": "Finance"
        })

# ---- Optional: accounting transactions (if relevant)
#for _, row in df_rechvorgang.iterrows():
#    events.append({
#        "case_id": row["objektnr"],
#        "activity": f"Accounting {row.get('vorgangart', 'Entry')}",
#        "timestamp": row["datum"],
#        "resource": "Accounting"
#    })

# ============= STEP 3: Convert to DataFrame =====================
df = pd.DataFrame(events)

# Convert timestamps to datetime
df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")

# Keep only rows with valid timestamps
df = df.dropna(subset=["timestamp"])

df = df.rename(columns={
    "case_id": "case:concept:name",
    "activity": "concept:name",
    "timestamp": "time:timestamp"
})

# ============= STEP 4: Convert to event log format =====================
df = dataframe_utils.convert_timestamp_columns_in_df(df)
event_log = log_converter.apply(df)

# ============= STEP 5: Apply Heuristics Miner =====================
net = heuristics_miner.apply_heu(event_log)

# ============= STEP 6: Visualize Process =====================
gviz = hn_visualizer.apply(net)
#hn_visualizer.view(gviz)

# Save as PNG
output_path = "heuristics_net_ReiterVogt.png"
hn_visualizer.save(gviz, output_path)

print("✅ Process mining complete! Check the visualized heuristic net.")
