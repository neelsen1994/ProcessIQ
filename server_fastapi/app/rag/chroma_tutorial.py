import uuid 
import chromadb
import pandas as pd
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction, MistralEmbeddingFunction, InstructorEmbeddingFunction
from sentence_transformers import SentenceTransformer
from langchain_ollama import OllamaEmbeddings
import os

os.environ["MISTRAL_API_KEY"] = "pEaJEBaKp9dx5qRPeZbxpCy77Bg2ZAs9"

# Best is mistral-embed, but its not free
mistral_ef  = MistralEmbeddingFunction(model="mistral-embed")
#ie_ef = InstructorEmbeddingFunction(model_name="hkunlp/instructor-xl", device="cuda")
senttrans_func = SentenceTransformerEmbeddingFunction(model_name="all-MiniLM-L6-v2")
senttrans_func_2 = SentenceTransformerEmbeddingFunction(model_name="all-mpnet-base-v2")
#ollama_ef = OllamaEmbeddings(model="nomic-embed-text") 
#st_ef = SentenceTransformer("all-MiniLM-L6-v2")

client = chromadb.Client()

collection = client.create_collection(name="Bottlenecks")
                                      #embedding_function=None)
                                      #embedding_function=senttrans_func_2)           # Either this or embedding_function=None

# Load the waiting_time.csv file to a pandas DataFrame
df = pd.read_csv("../waiting_time_df.csv") 

docs = [
    f"Case {row.case_id} waited {row.waiting_time_days:.2f} days "
    f"between {row.src} and {row.tgt}."
    for row in df.itertuples()
]

#embedder = SentenceTransformer("all-MiniLM-L6-v2")  # local, fast model
embedder = SentenceTransformer("all-mpnet-base-v2")
embeddings = embedder.encode(docs, batch_size=64, show_progress_bar=True)  # One shot embeddings creation, faster than default embedding during collection.add()
#embs = mistral_ef(input=docs)

#print(embeddings.shape)

metas = [{"case_id": row.case_id} for row in df.itertuples()]
ids = [str(uuid.uuid4()) for _ in range(len(docs))]

#collection.add(ids=[str(uuid.uuid4()) for _ in range(len(docs))], documents=docs, metadatas=[{"case_id": row.case_id} for row in df.itertuples()])
# Batch insert (Chroma max batch size ~5461)
BATCH_SIZE = 5000 

for i in range(0, len(docs), BATCH_SIZE):
    print("Batch:", i)
    collection.add(
        ids=ids[i:i+BATCH_SIZE],
        documents=docs[i:i+BATCH_SIZE],
        embeddings=embeddings[i:i+BATCH_SIZE],                         # OR this
        metadatas=metas[i:i+BATCH_SIZE]
    )

#print(collection.peek())

query_emb = embedder.encode(["Which cases had the longest delays for rechnung bezahlt?"])
results = collection.query(
    query_embeddings=query_emb, 
    n_results=5, 
    include=["documents", "metadatas"]
)

#results = collection.query(query_texts=["Which cases had the longest delays for rechnung bezahlt?"], n_results=5)

for i, query_results in enumerate(results["documents"]):
    print(f"Query {i+1}:")
    print("\n".join(query_results))
    print("\n")  # Newline for better readability



