# ==========================================
# INSERT PRE-COMPUTED TRACES INTO CHROMA DB
# ==========================================

import pandas as pd
import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer

# ------------------------------------------
# Load precomputed traces
# ------------------------------------------
# Example: event log with columns [case_id, activity, timestamp]
event_log_path = "event_log.csv"
df = pd.read_csv(event_log_path)

# Ensure correct sorting by case and time
df = df.sort_values(by=["case_id", "timestamp"])

# Group activities per case
traces = (
    df.groupby("case_id")["activity"]
    .apply(list)
    .reset_index(name="trace")
)

# Convert traces to text format
traces["trace_text"] = traces["trace"].apply(lambda acts: " → ".join(acts))

print("Loaded traces:", len(traces))
print(traces.head())

# ------------------------------------------
# Initialize Chroma client and collection
# ------------------------------------------
chroma_client = chromadb.Client(
    Settings(
        chroma_db_impl="duckdb+parquet",
        persist_directory="chroma_storage"  # directory to store embeddings
    )
)

collection_name = "process_traces"
collection = chroma_client.get_or_create_collection(name=collection_name)

# ------------------------------------------
# Generate embeddings for traces
# ------------------------------------------
# You can use OpenAI or a local model like all-MiniLM
embedder = SentenceTransformer("all-MiniLM-L6-v2")

embeddings = embedder.encode(traces["trace_text"].tolist(), convert_to_numpy=True)

# ------------------------------------------
# Insert into Chroma
# ------------------------------------------
collection.add(
    ids=[str(cid) for cid in traces["case_id"]],  # unique IDs
    documents=traces["trace_text"].tolist(),
    embeddings=embeddings.tolist(),
    metadatas=[{"case_id": str(cid)} for cid in traces["case_id"]],
)

chroma_client.persist()  # save to disk

print(f"Inserted {len(traces)} traces into Chroma collection '{collection_name}'")
