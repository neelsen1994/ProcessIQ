import os
from langchain.vectorstores import Chroma
from langchain_community.embeddings import OllamaEmbeddings
import chromadb
from app.vector_db import setup_vector_db
from pydantic import BaseModel


vector_db = setup_vector_db()

# Convert insights to documents
documents = []
for insight_type, data in vector_db.get_insights().items():
    doc_text = f"Process Mining Insight - {insight_type}: {str(data)}"
    documents.append(doc_text)

# Add to vector database
vector_db.add_texts(documents)