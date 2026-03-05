from pydantic import BaseModel
from langchain.memory import ConversationBufferMemory
from langchain.chains import ConversationalRetrievalChain
from langchain_community.llms import Ollama
from fastapi import FastAPI
from app.vector_db import setup_vector_db

app = FastAPI()

class ChatRequest(BaseModel):
    question: str
    session_id: str  # To maintain conversation history

@app.post("/chat/")
async def chat_with_insights(request: ChatRequest):
    # Initialize components
    llm = Ollama(model="llama2")  # Match your Ollama model
    vector_db = setup_vector_db()
    
    # Create memory for this session
    memory = ConversationBufferMemory(
        memory_key="chat_history",
        return_messages=True,
        input_key="question",
        output_key="answer",
        session_id=request.session_id
    )
    
    # Create retrieval chain
    qa_chain = ConversationalRetrievalChain.from_llm(
        llm=llm,
        retriever=vector_db.as_retriever(),
        memory=memory,
        return_source_documents=True
    )
    
    # Get response
    result = qa_chain({"question": request.question})
    
    return {
        "answer": result["answer"],
        "source_documents": [doc.page_content for doc in result["source_documents"]]
    }