from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from langchain_ollama import OllamaLLM
from langchain_core.prompts import ChatPromptTemplate
from langchain_chroma import Chroma
from chromadb import PersistentClient
from langchain_openai import OpenAIEmbeddings
import asyncio
import httpx
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware
from app.rag.get_embedding_function import get_embedding_function
import os
import json

load_dotenv()

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"

CHROMA_PATH = "chroma"

PROMPT_TEMPLATE = """
Answer the question based only on the following context:

{context}

---

Answer the question based on the above context: {question}
"""

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # your React dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load DB + Embeddings once at startup
embedding_function = get_embedding_function() #OpenAIEmbeddings()
db = Chroma(
    collection_name="Bottlenecks",
    persist_directory=CHROMA_PATH,
    embedding_function=embedding_function,
)
client = PersistentClient(path="./chroma")
print("Available collections:", client.list_collections())

model = OllamaLLM(model="llama3")


def format_prompt(query_text: str, results):
    context_text = "\n\n---\n\n".join([doc.page_content for doc, _score in results])
    prompt_template = ChatPromptTemplate.from_template(PROMPT_TEMPLATE)
    return prompt_template.format(context=context_text, question=query_text)


@app.post("/chat")
async def chat(request: Request):
    body = await request.json()
    query_text = body.get("question")

    # Step 1: Search DB
    results = db.similarity_search_with_score(query=query_text, k=3)
    prompt = format_prompt(query_text, results)

    # Step 2: Stream response from Ollama Docker
    async def event_generator():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST",
                    OLLAMA_URL,
                    json={"model": "llama3", "prompt": prompt, "stream": True, "options": {"keep_alive": "10m"}},
                ) as response:
                    async for line in response.aiter_lines():
                        if line.strip():
                            try:
                                data = json.loads(line)
                                if "response" in data and not data.get("done", False):
                                    yield f"data: {data['response']}"
                                    print(data['response'], end='', flush=True)
                                elif data.get("done", False):
                                    yield "data: [DONE]\n\n"
                            except json.JSONDecodeError:
                                # If a malformed line arrives, skip it
                                continue
        except Exception as e:
            print(f"Streaming error: {e}")
            yield f"data: [ERROR] {str(e)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )

    # Step 2: Stream response
    #async def event_generator():
    #    try:
    #        async for chunk in model.astream(prompt):
    #            yield f"data: {chunk}"  # each token or chunk
    #            print(chunk, end='', flush=True)
    #            await asyncio.sleep(0.1)  # allow other tasks
    #        yield "data: [DONE]\n\n"
    #    except Exception as e:
    #        print(f"Streaming error: {e}")
    #        yield "Error in streaming response"
#
#
    #return StreamingResponse(event_generator(), 
    #                         media_type="text/event-stream", 
    #                         headers={"Cache-Control": "no-cache",
    #                                  "Connection": "keep-alive",
    #                                # "X-Accel-Buffering": "no"
    #                                })


@app.post("/test-stream")
async def test_stream():
    async def simple_generator():
        text = "This is a test stream to check if streaming works properly. " \
        " A big corpus of text is a very large, systematic collection of authentic " \
        "language data—including electronic texts, web pages, books, newspapers, and more—used for " \
        "linguistic analysis and statistical study, and for training Artificial Intelligence (AI) models, " \
        "especially in natural language processing (NLP). Modern corpora contain billions of words and can be monolingual " \
        "(one language), parallel (texts in multiple languages), diachronic (spanning different time periods), or monitor corpora, " \
        "designed to track language changes over time. A big corpus of text is a very large, systematic collection of authentic " \
        "language data—including electronic texts, web pages, books, newspapers, and more—used for linguistic analysis and statistical" \
        " study, and for training Artificial Intelligence (AI) models, especially in natural language processing (NLP). Modern corpora " \
        "contain billions of words and can be monolingual (one language), parallel (texts in multiple languages), diachronic (spanning different time periods), " \
        "or monitor corpora, designed to track language changes over time. "
        words = text.split()
        for i, word in enumerate(words):
            yield f"data: {word} "
            await asyncio.sleep(0.5)  # Slow down for testing
        yield "data: [DONE]\n\n"
    
    return StreamingResponse(
        simple_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache",
                 "Connection": "keep-alive",
                 #"X-Accel-Buffering": "no"
                 }
    )

@app.post("/chat-test")
async def chat_test(request: Request):
    body = await request.json()
    query_text = body.get("question")
    
    async def test_generator():
        test_response = "This is a test response to check if streaming is working properly. "
        test_response += "You should see this text appearing character by character. "
        test_response += f"Your question was: {query_text}"
        
        for char in test_response:
            yield char
            print(char, end='', flush=True)
            await asyncio.sleep(0.3)
    
    return StreamingResponse(test_generator(), media_type="text/plain")
