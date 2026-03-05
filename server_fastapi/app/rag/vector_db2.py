# Imports
import chromadb
from langchain_chroma import Chroma
from sentence_transformers import SentenceTransformer
import pandas as pd
from tqdm import tqdm

def chunked(iterable, batch_size):
    for i in range(0, len(iterable), batch_size):
        yield iterable[i:i+batch_size]

# -------------------------
# 1. Load the dataframe
# -------------------------
df = pd.read_csv("../waiting_time_df.csv")

# Convert rows into "documents" (text chunks to embed)
docs = [
    f"Case {row.case_id} waited {row.waiting_time_days:.2f} days "
    f"between {row.src} and {row.tgt}."
    for _, row in df.iterrows()
]

# -------------------------
# 2. Compute embeddings (fast, in batch)
# -------------------------
print("Computing embeddings ...")
embedder = SentenceTransformer("all-MiniLM-L6-v2")  # local, fast model
embeddings = embedder.encode(docs, batch_size=64, show_progress_bar=True)

# Generate unique IDs for each row
ids = [f"row_{i}" for i in range(len(docs))]

# -------------------------
# 3. Setup Chroma client + collection
# -------------------------
print("Connecting to Chroma ...")
chroma_client = chromadb.PersistentClient(path="./chroma_db")

collection = chroma_client.get_or_create_collection(
    name="waiting_times",
    embedding_function=embeddings,
    client=chroma_client
)

# -------------------------
# 4. Add documents + embeddings
# -------------------------
print("Adding documents to Chroma ...")
#collection.add(
#    documents=docs,
#    embeddings=embeddings,
#    ids=ids
#)

batch_size = 5000  # must be <= 5461
for batch in tqdm(chunked(docs, batch_size)):
    ids_batch = [f"id_{i}" for i in range(len(batch))]
    collection.add(documents=batch, embeddings=embeddings, ids=ids_batch)

print(f"Inserted {len(docs)} rows into ChromaDB ✅")

# -------------------------
# 5. Similarity Search
# -------------------------
query = "Which cases had the longest delays for rechnung bezahlt?"
query_embedding = embedder.encode([query])[0]

results = collection.query(
    query_embeddings=[query_embedding],
    n_results=5
)

print("\nTop results:")
for doc, id in zip(results["documents"][0], results["ids"][0]):
    print(f"{id}: {doc}")
