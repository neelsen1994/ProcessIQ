# Add to your imports
import chromadb
from langchain_ollama import OllamaEmbeddings
from langchain_chroma import Chroma
import pandas as pd
from sentence_transformers import SentenceTransformer
from tqdm import tqdm


def chunked(iterable, batch_size):
    for i in range(0, len(iterable), batch_size):
        yield iterable[i:i+batch_size]

# Use Ollama embeddings (or any other LangChain embedding model)
embedding_function = OllamaEmbeddings(model="nomic-embed-text") 

# Load the waiting_time.csv file to a pandas DataFrame
df = pd.read_csv("../waiting_time_df.csv") 

docs = [
    f"Case {row.case_id} waited {row.waiting_time_days:.2f} days "
    f"between {row.src} and {row.tgt}."
    for _, row in df.iterrows()
]

print("Chroma started ...")
# Create or connect to ChromaDB collection
chroma_client = chromadb.PersistentClient(path="./chroma_db")
collection = Chroma(
    collection_name="waiting_times",
    embedding_function=embedding_function,
    client=chroma_client
)

batch_size = 5000  # must be <= 5461
for batch in tqdm(chunked(docs, batch_size)):
    ids_batch = [f"id_{i}" for i in range(len(batch))]
    collection.add(documents=batch, ids=ids_batch)

print("Chroma connected ...")

# Add documents
#collection.add_texts(docs, ids=[f"row_{i}" for i in range(len(docs))])

#batch_size = 500  # tune this depending on memory/DB
ids = [f"row_{i}" for i in range(len(docs))]
#
#for i in range(0, len(docs), batch_size):
#    batch_docs = docs[i:i+batch_size]
#    batch_ids = ids[i:i+batch_size]
#    collection.add_texts(batch_docs, ids=batch_ids)

embeddings = embedding_model.embed_documents(docs)  # one shot
collection.add_embeddings(embeddings=embeddings, ids=ids, metadatas=None)

print("Documents added to ChromaDB ... ")

query = "Which cases had the longest delays for rechnung bezahlt?"
results = collection.similarity_search(query, k=5)

for r in results:
    print(r.page_content)
