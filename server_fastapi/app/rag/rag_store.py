##################################################################################################
# This script is used to run the LLM prompts using Ollama API and generate insights from the 
# saved pdf and csv documents using Langchain and chromadb for the RAG framework.
##################################################################################################

# from langchain.document_loaders import DirectoryLoader
from langchain_community.document_loaders import DirectoryLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFDirectoryLoader
from langchain.schema import Document
# from langchain.embeddings import OpenAIEmbeddings
from langchain_openai import OpenAIEmbeddings
from langchain_chroma import Chroma
from get_embedding_function import get_embedding_function
import openai 
from dotenv import load_dotenv
import os
import argparse
import shutil
from tqdm import tqdm

# Load environment variables. Assumes that project contains .env file with API keys
load_dotenv()
#---- Set OpenAI API key 
# Change environment variable name from "OPENAI_API_KEY" to the name given in 
# your .env file.
openai.api_key = os.environ['OPENAI_API_KEY']

CHROMA_PATH = "../../chroma_2"
DATA_PATH = "../../data_de"
COLLECTION_NAME = "Bottlenecks_Deutch"


def main():

    # Usage:
    # Run this first to see your document's actual structure
    #documents = load_documents()
    #analyze_document_structure(documents)
    
    #chunks = smart_process_mining_splitter(documents)
    #analyze_chunks(chunks)
    #exit()

    # Check if the database should be cleared (using the --clear flag).
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Reset the database.")
    args = parser.parse_args()
    if args.reset:
        print("✨ Clearing Database")
        clear_database()

    # Create (or update) the data store.
    documents = load_documents()
    #chunks = smart_process_mining_splitter(documents) 
    chunks = split_documents(documents)
    add_to_chroma(chunks)

def analyze_document_structure(documents: list[Document]):
    """Analyze the actual structure of your document"""
    content = documents[4].page_content if documents else ""
    
    print("=== DOCUMENT STRUCTURE ANALYSIS ===")
    print(f"Total length: {len(content)} characters")
    print(f"Number of lines: {content.count(chr(10))}")
    print(f"Double newlines (\\n\\n): {content.count(chr(10) + chr(10))}")
    print(f"Markdown headers (####): {content.count('####')}")
    print(f"Single newlines (\\n): {content.count(chr(10))}")
    print(f"Periods: {content.count('.')}")
    print(f"Bullet points: {content.count('•') + content.count('- ')}")
    
    # Show first 500 chars to see actual format
    print(f"\n=== FIRST 500 CHARACTERS ===")
    print(content[:500])
    
    return content

def load_documents():
    loader = PyPDFDirectoryLoader(DATA_PATH)
    documents = loader.load()

    #print(f"Loaded {len(documents)} documents:")
    #for doc in documents:
    #    print(f"- {doc.metadata['source']}, pages: {doc.metadata.get('page', 'N/A')}")
    #    print(f"  Content preview: {doc.page_content[:100]}...")
    return documents

def smart_process_mining_splitter(documents: list[Document]):
    """
    Specialized splitter for process mining documents that preserves
    statistical groupings and logical sections
    """


    # Split on lines that start with multiple hash characters
    separators = [
        "\n#####",    # Level 3 - subsections
        "\n####",     # Level 2 - main sections  
        "\n###",      # Level 1 - major sections
        "\n## ",       # Alternative level 1
        "\n# ",        # Top level sections
        "\n\n",        # Fallback to paragraph breaks
        "\n",          # Fallback to line breaks
        ". ", "; ", ", ", " "
    ]
    # First split by major sections
    section_splitter = RecursiveCharacterTextSplitter(
        separators=separators,
        chunk_size=1000,
        chunk_overlap=200,
        length_function=len
    )
    
    sections = section_splitter.split_documents(documents)
    
    # Then split large sections while preserving statistical blocks
    final_chunks = []
    for section in sections:
        content = section.page_content
        
        # If section contains statistical data (numbers, lists), be more careful
        if any(char.isdigit() for char in content) and len(content) > 1000:
            # Split statistical data more carefully
            stat_splitter = RecursiveCharacterTextSplitter(
                separators=["\n\n", "\n• ", "\n- ", "\n", ". ", "; "],
                chunk_size=600,
                chunk_overlap=100,
                length_function=len
            )
            sub_chunks = stat_splitter.split_documents([section])
            final_chunks.extend(sub_chunks)
        else:
            # Regular text can use standard splitting
            final_chunks.append(section)
    
    return final_chunks

def analyze_chunks(chunks):
    print(f"Total chunks: {len(chunks)}")
    print(f"Chunk sizes: {[len(chunk.page_content) for chunk in chunks]}")
    
    # Check if important content is being split
    for i, chunk in enumerate(chunks[:18]):  # First 5 chunks
        print(f"\n--- Chunk {i} ({len(chunk.page_content)} chars) ---")
        print(chunk.page_content[:] + "...")
    
    return chunks

def split_documents(documents: list[Document]):
   text_splitter = RecursiveCharacterTextSplitter(
       chunk_size=800,          #800
       chunk_overlap=150,        #50
       length_function=len,
       separators=["\n\n", "\n", ". ", "! ", "? ", "; ", ", ", " ", ""],
       is_separator_regex=False,
       add_start_index=True
   )
   chunks = text_splitter.split_documents(documents)
   #print(chunks)
   #document = chunks[10]
   #print(document.page_content)
   #print(document.metadata)
   return chunks


def add_to_chroma(chunks: list[Document]):

    if COLLECTION_NAME == "Bottlenecks_OpenAI":
        print("Using OpenAI Embeddings")
        embedding_fn = OpenAIEmbeddings() 
    else:
        print("Using Ollama Embeddings")
        embedding_fn = get_embedding_function("huggingface")

    # Load the existing database.
    db = Chroma(
        collection_name=COLLECTION_NAME, persist_directory=CHROMA_PATH, embedding_function=embedding_fn 
    )

    # Calculate Page IDs.
    chunks_with_ids = calculate_chunk_ids(chunks)

    # Add or Update the documents.
    existing_items = db.get(include=[])  # IDs are always included by default
    existing_ids = set(existing_items["ids"])
    print(f"Number of existing documents in DB: {len(existing_ids)}")

    # Only add documents that don't exist in the DB.
    new_chunks = []
    for chunk in chunks_with_ids:
        if chunk.metadata["id"] not in existing_ids:
            new_chunks.append(chunk)

    if len(new_chunks):
        print(f"👉 Adding new documents: {len(new_chunks)}")
        
        batch_size = 5  # adjust based on memory / speed tradeoff - 1 Chunk = 1 Document = 800 tokens = 16 lines approx of 50 characters each line; 5 chunks takes 2 sec to store
        total = len(new_chunks)
        new_chunk_ids = [chunk.metadata["id"] for chunk in new_chunks]
        
        for i in tqdm(range(0, total, batch_size), desc="Adding docs to Chroma"):
            batch_docs = new_chunks[i : i+batch_size]
            batch_ids = new_chunk_ids[i : i+batch_size]
            db.add_documents(batch_docs, ids=batch_ids)


        
        #db.add_documents(new_chunks, ids=new_chunk_ids)
        #db.persist()
    else:
        print("✅ No new documents to add")

def calculate_chunk_ids(chunks):

    # This will create IDs like "data/monopoly.pdf:6:2"
    # Page Source : Page Number : Chunk Index

    last_page_id = None
    current_chunk_index = 0

    for chunk in chunks:
        source = chunk.metadata.get("source")
        page = chunk.metadata.get("page")
        current_page_id = f"{source}:{page}"

        # If the page ID is the same as the last one, increment the index.
        if current_page_id == last_page_id:
            current_chunk_index += 1
        else:
            current_chunk_index = 0

        # Calculate the chunk ID.
        chunk_id = f"{current_page_id}:{current_chunk_index}"
        last_page_id = current_page_id

        # Add it to the page meta-data.
        chunk.metadata["id"] = chunk_id

    return chunks

def save_to_chroma(chunks: list[Document]):
    # Clear out the database first.
    if os.path.exists(CHROMA_PATH):
        shutil.rmtree(CHROMA_PATH)

    # Create a new DB from the documents.
    db = Chroma.from_documents(
        chunks, OpenAIEmbeddings(), persist_directory=CHROMA_PATH
    )
    db.persist()
    print(f"Saved {len(chunks)} chunks to {CHROMA_PATH}.")


def clear_database():
    if os.path.exists(CHROMA_PATH):
        shutil.rmtree(CHROMA_PATH)


if __name__ == "__main__":
    main()