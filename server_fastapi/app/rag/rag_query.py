from langchain_ollama import OllamaLLM
from langchain_core.prompts import ChatPromptTemplate
import argparse
from langchain_chroma import Chroma
from get_embedding_function import get_embedding_function
from chromadb import PersistentClient
from langchain.schema import Document
from langchain_openai import OpenAIEmbeddings
from langchain_community.document_loaders import PyPDFDirectoryLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter


CHROMA_PATH = "../../chroma_2"   #"../../chroma"
DATA_PATH = "../../data_de"      #"../../data"

COLLECTION_NAME = "Bottlenecks_Deutch"   #"Bottlenecks"

#PROMPT_TEMPLATE = """
#Answer the question based only on the following context:
#
#{context}
#
#---
#
#Answer the question based on the above context: {question}
#"""


PROMPT_TEMPLATE = """
Beantworten Sie die Frage ausschließlich anhand des folgenden Kontextes:

{context}

---

Beantworten Sie die Frage anhand des obigen Kontextes: {question}
"""


def main():
    # Create CLI.
    #debug_database()
    #debug_chunking()
    #exit()
    parser = argparse.ArgumentParser()
    parser.add_argument("query_text", type=str, help="The query text.")
    args = parser.parse_args()
    query_text = args.query_text
    query_rag(query_text)


def query_rag(query_text: str):
    # Prepare the DB.
    embedding_function = get_embedding_function("huggingface") #OpenAIEmbeddings() #get_embedding_function()
    db = Chroma(collection_name=COLLECTION_NAME, persist_directory=CHROMA_PATH, embedding_function=embedding_function)
    ###### only to test chroma client directly ###
    client = PersistentClient(path="../../chroma_2")
    print("All Collections in the DB", client.list_collections())
    #############################################

    # Search the DB.
    results = db.similarity_search_with_score(query=query_text, k=3)

    print("Search results:")
    for i, (doc, score) in enumerate(results):
        print(f"Result {i+1} (Score: {score:.3f}):")
        print(f"Content: {doc.page_content[:200]}...")
        print(f"Source: {doc.metadata.get('source', 'N/A')}")
        print(f"Page: {doc.metadata.get('page', 'N/A')}")
        print("---")

    context_text = "\n\n---\n\n".join([doc.page_content for doc, _score in results])
    prompt_template = ChatPromptTemplate.from_template(PROMPT_TEMPLATE)
    prompt = prompt_template.format(context=context_text, question=query_text)
    # print(prompt)

    model = OllamaLLM(model="llama3")
    response_text = model.invoke(prompt)

    sources = [doc.metadata.get("id", None) for doc, _score in results]
    formatted_response = f"Response: {response_text}\nSources: {sources}"
    print(formatted_response)
    return response_text

def load_documents():
    loader = PyPDFDirectoryLoader(DATA_PATH)
    documents = loader.load()

    print(f"Loaded {len(documents)} documents:")
    for doc in documents:
        print(f"- {doc.metadata['source']}, pages: {doc.metadata.get('page', 'N/A')}")
        print(f"  Content preview: {doc.page_content[:100]}...")
    return documents

def split_documents(documents: list[Document]):
   text_splitter = RecursiveCharacterTextSplitter(
       chunk_size=800,
       chunk_overlap=50,
       length_function=len,
       separators=["\n\n", "\n", ". ", " ", ""],
       is_separator_regex=False,
       add_start_index=True
   )
   chunks = text_splitter.split_documents(documents)
   return chunks

def debug_database():
    embedding_function = get_embedding_function()
    db = Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=CHROMA_PATH, 
        embedding_function=embedding_function
    )
    
    # Check collection info
    print("Collection count:", db._collection.count())
    
    # Get some sample documents
    sample_docs = db.get(limit=17)
    print("Sample documents in DB:")
    for i, doc_id in enumerate(sample_docs['ids']):
        print(f"Doc {i+1}: {doc_id}")
        # You can also print metadata or content snippets

def debug_chunking():
    documents = load_documents()
    chunks = split_documents(documents)
    
    # Find chunks containing your specific content
    target_phrases = [
        "top 3 bottlenecks",
        "in arbeit Black Hole", 
        "Post-Payment Delay",
        "Quote-to-Work Handoff"
    ]
    
    for i, chunk in enumerate(chunks):
        content = chunk.page_content.lower()
        for phrase in target_phrases:
            if phrase.lower() in content:
                print(f"✅ Found '{phrase}' in chunk {i}:")
                print(f"   Content: {chunk.page_content}...")
                print(f"   Metadata: {chunk.metadata}")
                print("---")


if __name__ == "__main__":
    main()