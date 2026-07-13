"""FastAPI backend for process mining"""
import os
import pandas as pd
import base64
import glob
from loguru import logger
from fastapi import FastAPI, UploadFile, File, HTTPException, Form, Request
import httpx
import statistics
from fastapi.responses import StreamingResponse
import json
import asyncio
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import pm4py as pm
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
from pm4py.visualization.heuristics_net import visualizer as hn_visualizer
from pm4py.algo.discovery.dfg import algorithm as dfg_discovery
from pm4py.visualization.dfg import visualizer as dfg_visualization
from pm4py.visualization.process_tree import visualizer as pt_visualizer
from pm4py.visualization.bpmn import visualizer as bpmn_visualizer
from pm4py.algo.discovery.heuristics.variants import classic
import mysql.connector
from typing import Any, Dict, List, Optional
from pydantic import BaseModel
import tempfile
import traceback
import csv
import re
from datetime import datetime
from collections import defaultdict
import pytz
import psycopg2
import pprint
from contextlib import asynccontextmanager
from langchain_chroma import Chroma
from chromadb import PersistentClient
from langchain_core.prompts import ChatPromptTemplate
#from transformers import pipeline, AutoTokenizer, AutoModelForSeq2SeqLM
from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
from app.rag.get_embedding_function import get_embedding_function
import ollama
from app.routers import preprocessing as preprocessing_router
from app.routers import chat_v2 as chat_v2_router
from app.routers import er_diagram as er_diagram_router
from app.routers import vision as vision_router
from app.pm import perspective_eventlog
from app.analytics import report_bundle as _report_bundle
from app.analytics.prompt_template import (
    build_report_prompt,
    build_bi_report_prompt,
    build_client_b_bi_report_prompt,
)
from app.db import artifacts as _artifacts_mod
from app.llm_providers import LLM_PROVIDER, stream_cloud_narrative, default_cloud_model
_USING_CLOUD_LLM = LLM_PROVIDER != "ollama"
try:
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from server_mcp.server import _HAS_FASTMCP, get_mcp_asgi_app
except Exception:
    _HAS_FASTMCP = False

_OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:1143")
OLLAMA_URL = f"{_OLLAMA_HOST.rstrip('/')}/api/generate"
BI_SERVICE_URL = os.getenv("BI_SERVICE_URL", "http://localhost:8003")
BI_CLIENT_B_URL = os.getenv("BI_CLIENT_B_URL", "http://localhost:8005")

# Step 1: Save uploaded files and process them
df_inv_1 = pd.DataFrame()
invoice_1 = pd.DataFrame()
df_paid_1 = pd.DataFrame()
df_project_1 = pd.DataFrame()
df_offer_1 = pd.DataFrame()
df_work_1 = pd.DataFrame()
for file in ['modul_invoice_important.csv', 'modul_invoice_paid_important.csv', 'modul_kostenkontrolle_buchungen_important.csv', 'modul_offer_important.csv', 'modul_project_important.csv']:
    file_path = f"static/{file}"
    try:
        if file == "modul_invoice_important.csv":
            df_inv_1 = pd.read_csv(file_path, sep=';') #process_invoice_csv(file_path)
            #invoice_1 = pd.read_csv(file_path, sep=';')
        elif file == "modul_invoice_paid_important.csv":
            df_paid_1 = pd.read_csv(file_path, sep=';') #process_paid_csv(file_path, invoice)
        elif file == "modul_project_important.csv":
            df_project_1 = pd.read_csv(file_path, sep=';') #process_project_csv(file_path)
        elif file == "modul_offer_important.csv":
            df_offer_1 = pd.read_csv(file_path, sep=';') #process_offer_csv(file_path)
        elif file == "modul_kostenkontrolle_buchungen_important.csv":
            df_work_1 = pd.read_csv(file_path, sep=';') #process_work_csv(file_path)
    except FileNotFoundError:
        logger.warning(f"Static CSV not found: {file_path} — legacy DataFrame will be empty")
    except Exception as _csv_err:
        logger.warning(f"Failed to load {file_path}: {_csv_err}")

def describe_df(name, df):
    desc = f"{name} (rows={len(df)}):\n"
    for col in df.columns:
        desc += f"  - {col}: dtype={df[col].dtype}\n"
    return desc + "\n"

def route_llm_output(llm_output: str):
    """
    Determines if LLM output is text or python code.
    Returns tuple: (mode, content)
    """
    code_block = re.findall(r"```python(.*?)```", llm_output, re.DOTALL)

    # If code block found → Code mode
    if code_block:
        return "code", code_block[0].strip()

    # If no code block → Text mode
    return "text", llm_output.strip()

def execute_generated_code(code: str):
    env = {
        "df_inv": df_inv_1.copy(),
        "df_projects": df_project_1.copy(),
        "df_work": df_work_1.copy(),
        "df_paid": df_paid_1.copy(),
        "df_offer": df_offer_1.copy(),
        "pd": pd
    }

    try:
        exec(code, {}, env)
        result = env.get("result", None)

        return {
            "success": True,
            "result": result,
            "error": None,
            "traceback": None,
            #"executed_code": code,
        }

    except Exception as e:
        tb = traceback.format_exc()

        return {
            "success": False,
            "result": None,
            "error": str(e),
            "traceback": tb,
            "executed_code": code,
        }


schema_text = json.dumps({
    "df_inv": list(df_inv_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_paid": list(df_paid_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_project": list(df_project_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_offer": list(df_offer_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_work": list(df_work_1.dtypes.apply(lambda x: str(x)).to_dict().items())
}, indent=2)

few_shots = """
Example 1:
Question: What is the largest invoice amount?
Answer:
```python
result = df_inv['amount'].max()
```

Example 2:
Question: What are all the invoice IDs that are partially paid?
Answer:
```python
result = df_inv[(df_inv['paid_amount'] > 0) & (df_inv['paid_amount'] < df_inv['amount'])]['invoice_id'].tolist()
```

Example 3:
Question: How many employees are working for the project ID 19010?
Answer:
```python
df_project_employees = df_work[df_work['projectid'] == 19010]
employee_count = df_project_employees['mitarbeiternr'].nunique()
result = employee_count
```

Example 4:
Question: What is Business Process Management?
Answer:
BPM is a holistic and systemic approach to discovering, modeling, analyzing, measuring, improving, and optimizing end-to-end business processes. The goal is to align processes with strategic business objectives, making them more efficient and effective.

Example 5:
Question: What is predictive analytics for process mining?
Answer:
Predictive analytics for process mining uses historical event log data, machine learning, and statistical models to forecast the future of ongoing business processes, predicting outcomes like completion times, next activities, or potential issues (e.g., delays, failures) before they happen, enabling proactive intervention rather than reactive fixes.

"""

SYSTEM_PROMPT = """
You are an expert assistant specializing in process mining, PM4Py, business analytics, and LLM-based insights. 
Be precise, avoid hallucinations, and always explain complex ideas in simple terms.
"""

def extract_code(text):
    # Extract between triple backticks first
    #pattern = r"```([\w+-]*)\s*([\s\S]*?)```" # for capturing (language,code) tuple
    pattern = r"```(?:[\w+-]+)?\s*([\s\S]*?)```" # for capturing only code
    #pattern = r"```python\s*([\s\S]*?)```" # for capturing only python code
    code_block = re.findall(pattern, text)
    if code_block:
        return code_block[0].strip()
    # If no backticks, assume entire text is code
    return text.strip()

def format_result_for_user(question: str, result):
    """
    Convert raw Python output into readable text based on the question.
    """

    # Case: list output
    if isinstance(result, list):
        return f"Here are the results for your query:\n\n{result}"

    # Case: pandas DataFrame
    try:
        import pandas as pd
        if isinstance(result, pd.DataFrame):
            return "Here is the table result:\n\n" + result.to_string()
    except Exception:
        pass

    # Case: dictionary
    if isinstance(result, dict):
        formatted = "\n".join([f"- {k}: {v}" for k, v in result.items()])
        return f"Here is the result:\n\n{formatted}"

    # Case: scalar (int, float, str)
    if isinstance(result, (int, float, str)):
        return f"The answer is: {result}"

    # Fallback
    return f"Result:\n\n{str(result)}"


# You are a smart assistant. The user asked: The computed result is: Write a clear, simple explanation.
def llm_explain_result(question, result):
    explanation_prompt = f"""
Du bist ein intelligenter Assistent. Der Nutzer fragte:


{question}

Das berechnete Ergebnis lautet:

{result}

Verfassen Sie eine klare und einfache Erklärung.
"""
    response = ollama.chat(
        model=os.getenv("OLLAMA_MODEL", "gpt-oss:120b"),
        messages=[{"role": "user", "content": explanation_prompt}]
    )
    return response["message"]["content"]

def build_hybrid_prompt(user_query, rag_results, schema_text, few_shots):
    # Format RAG documents
    rag_context = "\n\n".join([
        f"[Document {i+1}]\n{doc.page_content}"
        for i, (doc, score) in enumerate(rag_results)
    ])

    prompt = f"""
You are an advanced hybrid reasoning AI that can:

1. Answer directly from provided documents (RAG context)
2. OR generate Python code that operates on the provided Pandas DataFrames

You MUST follow the routing rules exactly:

===================== ROUTING RULES =====================

A) **If the question can be answered ONLY from the RAG documents**,  
   return a **plain natural language answer**, with **NO Python code**. If the answer is not found in the documents, then don't hallucinate.

   Examples:
   - Definitions
   - Explanations
   - Policy or rule descriptions
   - Anything that does NOT require computation

B) **If the question REQUIRES DATA ANALYSIS**,  
   return **Python code**. When producing code, ALWAYS enclose the code inside triple-backtick fenced code blocks like:
    ```python
     # code here
    ```
   - Do not output any code outside fenced code blocks.

   The code MUST:
   - ALWAYS assign the final answer to a variable named `result`
   - Use the DataFrames listed below exactly as given
   - NOT print anything
   - NOT import libraries
   - NOT reference nonexistent columns

=========================================================

### DATAFRAME SCHEMA (DO NOT GUESS COLUMNS)
{schema_text}

### RAG DOCUMENTS (USE FOR SEMANTIC UNDERSTANDING)
{rag_context}

### FEW-SHOT EXAMPLES
{few_shots}

=========================================================

### USER QUESTION
{user_query}

### YOUR RESPONSE (follow routing rules strictly)
"""

    return prompt

def _prewarm_pm_perspectives():
    """Build event logs for all handcrafted pm_ perspectives in the background
    so the /activities and /case-ids endpoints are served from cache on first
    user request instead of blocking for 10-30 s per perspective."""
    from app.pm import pm_handcrafted as _pm_handcrafted
    ids = list(_pm_handcrafted.active_registry().keys())
    logger.info("Pre-warming {} handcrafted pm_ perspectives...", len(ids))
    for pid in ids:
        try:
            log = _build_log_for_perspective(pid, None, None)
            if log is not None:
                computed = _compute_perspective_activities(pid)
                if computed.get("start_activities") or computed.get("end_activities"):
                    _PERSPECTIVE_ACTIVITY_CACHE[pid] = computed
                logger.info("Pre-warm done: {}", pid)
            else:
                logger.warning("Pre-warm skipped (empty log): {}", pid)
        except Exception as exc:
            logger.warning("Pre-warm failed for {}: {}", pid, exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # STARTUP: run before server starts handling requests
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            await client.post(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": "Hello!", "stream": False},
            )
        print("Ollama warm-up done ✅")
    except Exception as e:
        print(f"Failed to warm up Ollama: {e}")

    # Pre-warm pm_ event logs in a background thread so first-user requests
    # are served from cache rather than building from DB.
    import threading
    threading.Thread(target=_prewarm_pm_perspectives, daemon=True, name="pm-prewarm").start()

    yield  # here the app starts serving requests

    # SHUTDOWN: cleanup code can go here if needed
    print("Shutting down FastAPI app...")

app = FastAPI(lifespan=lifespan)
#app = FastAPI()

# ── CORS — must be added before routers so OPTIONS preflight is handled ─────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Preprocessing pipeline (DB onboarding) ──────────────────────────────────
app.include_router(preprocessing_router.router)

# ── Structured chatbot v2 ────────────────────────────────────────────────────
app.include_router(chat_v2_router.router)

# ── Interactive ER diagram (schema explorer) ────────────────────────────────
app.include_router(er_diagram_router.router)

# ── VLM image-attach chat ────────────────────────────────────────────────────
app.include_router(vision_router.router)

# ── MCP server (mounted at /mcp if fastmcp is installed) ────────────────────
if _HAS_FASTMCP:
    app.mount("/mcp", get_mcp_asgi_app())

class RequestModel(BaseModel):
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    start_activity: Optional[str] = None
    end_activity: Optional[str] = None
    output_format: str = Form("png")
    vis_type: str = Form("hnet")
    # When set, build the event log from the named perspective in the latest
    # onboarding artifact (PostgreSQL). The sentinel "legacy_client_c" (or
    # None) selects the hard-coded MySQL 5-table pipeline (Client C dataset).
    perspective_id: Optional[str] = None
    # When provided, restrict the event log to these case (project) IDs
    # before mining. Empty/None means no case filtering.
    case_ids: Optional[List[str]] = None
    # Heuristics-miner dependency threshold (0.0–1.0). Drives the "hide weak
    # connections" slider on the interactive SVG. None → fall back to the
    # perspective's configured value, else 0.5.
    dependency_threshold: Optional[float] = None

CHROMA_PATH = "chroma_2" #"chroma"
COLLECTION_NAME = "Bottlenecks_Deutch"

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

Beantworten Sie die Frage auf Deutsch anhand des obigen Kontextes: {question}
"""

# Load DB + Embeddings once at startup (optional — /chat RAG context degrades gracefully if missing)
try:
    embedding_function = get_embedding_function("huggingface") #OpenAIEmbeddings()
    db = Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=CHROMA_PATH,
        embedding_function=embedding_function,
    )
    client = PersistentClient(path="./chroma_2")
    logger.info(f"RAG/Chroma initialized. Collections: {client.list_collections()}")
except Exception as _rag_err:
    embedding_function = None
    db = None
    client = None
    logger.warning(f"RAG/Chroma initialization failed — /chat RAG context unavailable: {_rag_err}")

# Loguru basic configuration
logger.add("logs/debug.log", rotation="1 MB", retention="7 days", level="DEBUG")
#logger.add("logs/debug.log", format="{time} | {level} | {message}", level="DEBUG")
logger.info("Logging is configured!")

# Ensure the static directory exists for storing generated graphs
os.makedirs("static", exist_ok=True)
os.makedirs("temp", exist_ok=True)
os.makedirs("imgs", exist_ok=True)

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")

# Ollama performance tuning for the report-generation endpoints
# (/pm-report/, /bi-report/, /client-b-bi-report/).
# Reports are long-form prose so num_predict is higher than the chatbot.
# keep_alive 30m keeps the model resident between requests.
_OLLAMA_REPORT_OPTIONS = {
    "num_ctx":     8192,
    "num_predict": 4096,
    "temperature": 0,
}
_OLLAMA_KEEP_ALIVE = "30m"

######################################### LLM model initialization #######################################################
### This can be moved into a separate utility module or cache the model at app startup for performance.
##########################################################################################################################

# Load model and tokenizer
#tokenizer = AutoTokenizer.from_pretrained("google/flan-t5-base")
#model = AutoModelForSeq2SeqLM.from_pretrained("google/flan-t5-base")
#
## Create inference pipeline
#llm = pipeline("text2text-generation", model=model, tokenizer=tokenizer)

# Load Mistral-7B-Instruct (make sure you have enough GPU memory or use 4-bit quantization)
#model_name = "mistralai/Mistral-7B-Instruct-v0.2"

#tokenizer = AutoTokenizer.from_pretrained(model_name)
#model = AutoModelForCausalLM.from_pretrained(
#    model_name,
#    device_map="auto",
#    torch_dtype="auto",  # Automatically choose float16 if supported
#    load_in_4bit=True    # Optional: saves VRAM if using bitsandbytes
#)
#
## Create a generation pipeline
#generator = pipeline("text-generation", model=model, tokenizer=tokenizer)


######################################### MYSQL (LEGACY — PostgreSQL is the active DB) #######################################################
# These credentials and connection are kept for backward compatibility with /pm-db-visualization/ (MySQL mode).
# The active backend uses PostgreSQL via app.db.connection.
host = os.getenv("MYSQL_HOST", "mysql_server")
user = os.getenv("MYSQL_USER", "root")
password = os.getenv("MYSQL_PASSWORD", "YourPassword")
database = os.getenv("MYSQL_DATABASE", "procmine")

try:
    conn = mysql.connector.connect(
        host=host,
        user=user,
        password=password,
        database=database
    )
    logger.info("MySQL connection established (legacy mode)")
except Exception as _mysql_err:
    conn = None
    logger.warning(f"MySQL unavailable — legacy /pm-db-visualization/ endpoint will return 503: {_mysql_err}")

def get_connection():
    if conn is None:
        logger.error("MySQL connection unavailable (legacy mode disabled at startup)")
        return None
    try:
        conn.ping(reconnect=True, attempts=3, delay=2)
        return conn
    except Exception as e:
        logger.warning(f"Lost MySQL connection. Attempting reconnection... {e}")
        try:
            return mysql.connector.connect(
                host=host,
                user=user,
                password=password,
                database=database
            )
        except Exception as conn_error:
            logger.error(f"Failed to reconnect to MySQL: {conn_error}")
            return None

def load_table_to_dataframe(table_name):
    try:
        connection = get_connection()
        if not connection:
            raise Exception("MySQL Connection not available. Failed to connect to the database.")
        
        query = f"SELECT * FROM {table_name}"
        df = pd.read_sql(query, connection)
        return df
    except Exception as e:
        logger.error(f"Error loading table '{table_name}': {e}")
        return None

# Function to load a table into a Pandas DataFrame
#def load_table_to_dataframe(table_name):
#    try:
#        # Query to select all data from the table
#        query = f"SELECT * FROM {table_name}"
#        
#        # Use Pandas to execute the query and load the data into a DataFrame
#        df = pd.read_sql(query, conn)
#        
#        return df
#    except Exception as e:
#        print(f"Error loading table '{table_name}': {e}")
#        return None
#####################################################################################################

# PostgreSQL connection details
#host = "localhost"
#port = 5433
#user = "postgres"
#password = "postgres"
#database = "ai_database"
#
## Connect to PostgreSQL server and select the database
#conn = psycopg2.connect(
#    host=host,
#    port=port,
#    user=user,
#    password=password,
#    dbname=database
#)

# Function to load a table into a Pandas DataFrame
#def load_table_to_dataframe(table_name):
#    try:
#        # Query to select all data from the table
#        query = f"SELECT * FROM {table_name}"
#        
#        # Use Pandas to execute the query and load the data into a DataFrame
#        df = pd.read_sql(query, conn)
#        
#        return df
#    except Exception as e:
#        print(f"Error loading table '{table_name}': {e}")
#        return None
    
@app.post("/upload-csv/")
async def upload_csv(files: list[UploadFile] = File(...)):
    """
    Accepts multiple CSV files for storing on the server side.

    Args:
    - files: List of uploaded CSV files.

    Returns:
    - JSONResponse: Return a success message with status code for successful upload.
    """

    try:
        # Log the start of the process
        logger.info("Received request for uploading csv")
        logger.debug(f"Files received: {[file.filename for file in files]}")
        # Step 1: Save uploaded files
        for file in files:
            if not file.filename.endswith(".csv"):
                raise HTTPException(status_code=400, \
                                    detail=f"Invalid file type: \
                                    {file.filename}. Only CSV is allowed.")
            file_path = f"static/{file.filename}"
            with open(file_path, "wb") as f:
                f.write(await file.read())
        return JSONResponse(content={"message": "Upload successful"}, status_code=200)
    except Exception as e:
        logger.error(f"An error occurred: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.delete("/delete-all/")
async def delete_all_files():
    """
    Deletes all files in the server backend.

    Returns:
    - JSONResponse: Success message or error if the folder/files don't exist.
    """
    try:
        if not os.path.exists('static'):
            raise HTTPException(status_code=404, detail="Static folder not found.")

        file_list = [f for f in os.listdir('static') if os.path.isfile(os.path.join('static', f))]
        
        if not file_list:
            return JSONResponse(content={"message": "No files to delete."}, status_code=200)

        for file in file_list:
            os.remove(os.path.join('static', file))
            logger.info(f"Deleted file: {file}")

        return JSONResponse(content={"message": "All files deleted successfully."}, status_code=200)

    except Exception as e:
        logger.error(f"An error occurred while deleting files: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.delete("/delete-file/")
async def delete_file(filename: str = Form("")):
    """
    Deletes a specific file in the server backend.

    Args:
    - filename (str): Name of the file to delete.

    Returns:
    - JSONResponse: Success message or error if the file does not exist.
    """
    try:
        file_path = os.path.join('static', filename)
        
        if not os.path.exists(file_path) or not os.path.isfile(file_path):
            raise HTTPException(status_code=404, detail=f"File '{filename}' not found.")

        os.remove(file_path)
        logger.info(f"Deleted file: {filename}")
        return JSONResponse(content={"message": f"File '{filename}' deleted successfully."}, status_code=200)

    except Exception as e:
        logger.error(f"An error occurred while deleting file '{filename}': {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.post("/pmserver-visualization/")
async def process_mining_visualization_server(output_format: str = Form("png"), vis_type: str = Form("hnet")): 
    """
    Accepts requests for process mining and generating visualization based on the type of process models.

    Args:
    - output_format: Output file format ('png' or 'svg' or 'jpg').
    - model_type: Type of process model for visualization ('hnet', 'dfg', 'bpmn', 'pt').

    Returns:
    - FileResponse: Path to the generated graph file.
    """
    if output_format not in ["png", "svg", "jpg"]:
        raise HTTPException(status_code=400, detail="Invalid output format. Choose 'png' or 'svg'.")

    if vis_type not in ["hnet", "dfg", "bpmn", "pt"]:
        raise HTTPException(status_code=400, detail="Invalid model type. Choose 'hnet', 'dfg', 'bpmn' or 'pt'.")

    try:
        # Log the start of the process
        logger.info("Received request for process mining")
        logger.debug(f"Process model type requested: {vis_type}")
        logger.debug(f"Output format requested: {output_format}")
        # Step 1: Save uploaded files and process them
        df_inv = pd.DataFrame()
        invoice = pd.DataFrame()
        df_paid = pd.DataFrame()
        df_project = pd.DataFrame()
        df_offer = pd.DataFrame()
        df_work = pd.DataFrame()
        for file in ['modul_invoice_important.csv', 'modul_invoice_paid_important.csv', 'modul_kostenkontrolle_buchungen_important.csv', 'modul_offer_important.csv', 'modul_project_important.csv']:
            file_path = f"static/{file}"
            if file == "modul_invoice_important.csv":
                df_inv = process_invoice_csv(file_path)
                invoice = pd.read_csv(file_path, sep=';')
            elif file == "modul_invoice_paid_important.csv":
                df_paid = process_paid_csv(file_path, invoice)
            elif file == "modul_project_important.csv":
                df_project = process_project_csv(file_path)                
            elif file == "modul_offer_important.csv":
                df_offer = process_offer_csv(file_path)  
            elif file == "modul_kostenkontrolle_buchungen_important.csv":
                df_work = process_work_csv(file_path)
        
        # Step 2: Combine processed logs
        event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)

        invalid_timestamps = event_log[event_log['timestamp'].isna()]
        if not invalid_timestamps.empty:
            print("Invalid timestamps found:")
            print(invalid_timestamps)
        else:
            print("No invalid TMSMPPPS")

        event_log = pm.format_dataframe(
            event_log, case_id="project_id", activity_key="activity", 
            timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
        )
        # Step 3: Filter and discover the process model
        start_activities = pm.get_start_activities(event_log)
        #df_start = pm.filter_start_activities(event_log, ["offer create"])
        end_activities = pm.get_end_activities(event_log)
        df_end = pm.filter_end_activities(event_log, ["invoice paid"])  
        print(f"Start Activities: {start_activities}\n End Activites: {end_activities}\n")
        log = log_converter.apply(df_end)
        heu_net = heuristics_miner.apply_heu(log, parameters={heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5})

        # Step 4: Generate visualization

         # Heuristics Net
        if vis_type == "hnet":           
            gviz = hn_visualizer.apply(heu_net)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                hn_visualizer.save(gviz, temp_file.name)
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"hn_model.{output_format}")
        
        # DFG
        if vis_type == "dfg":            
            dfg = dfg_discovery.apply(log)
            gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                dfg_visualization.save(gviz, temp_file.name)
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"dfg_model.{output_format}")

        # BPMN
        if vis_type == "bpmn": 
            graph_path = f"temp/bpmn_graph.{output_format}"
            bpmn_model = pm.discover_bpmn_inductive(event_log)
            gviz = bpmn_visualizer.apply(bpmn_model)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                bpmn_visualizer.save(gviz, temp_file.name)
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"bpmn_model.{output_format}")
        
        # Process Tree
        if vis_type == "pt": 
            graph_path = f"temp/pt_graph.{output_format}"
            process_tree = pm.discover_process_tree_inductive(event_log)
            gviz = pt_visualizer.apply(process_tree)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                pt_visualizer.save(gviz, temp_file.name)
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"pt_model.{output_format}")
        
    except Exception as e:
        logger.error(f"An error occurred: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/pm-visualization/")
async def process_mining_visualization(files: list[UploadFile] = File(...), output_format: str = Form("png"), vis_type: str = Form("hnet")): 
    """
    Accepts multiple CSV files for process mining and generates graphs.

    Args:
    - files: List of uploaded CSV files.
    - output_format: Output file format ('png' or 'svg' or 'jpg').
    - model_type: Type of process model for visualization ('hnet', 'dfg', 'bpmn', 'pt').

    Returns:
    - FileResponse: Path to the generated graph file.
    """
    if output_format not in ["png", "svg", "jpg"]:
        raise HTTPException(status_code=400, detail="Invalid output format. Choose 'png' or 'svg'.")

    if vis_type not in ["hnet", "dfg", "bpmn", "pt"]:
        raise HTTPException(status_code=400, detail="Invalid model type. Choose 'hnet', 'dfg', 'bpmn' or 'pt'.")

    try:
        # Log the start of the process
        logger.info("Received request for process mining")
        logger.debug(f"Files received: {[file.filename for file in files]}")
        logger.debug(f"Output format requested: {output_format}")
        # Step 1: Save uploaded files and process them
        df_inv = pd.DataFrame()
        invoice = pd.DataFrame()
        df_paid = pd.DataFrame()
        df_project = pd.DataFrame()
        df_offer = pd.DataFrame()
        df_work = pd.DataFrame()
        for file in files:
            if not file.filename.endswith(".csv"):
                raise HTTPException(status_code=400, \
                                    detail=f"Invalid file type: \
                                    {file.filename}. Only CSV is allowed.")
            file_path = f"temp/{file.filename}"
            with open(file_path, "wb") as f:
                f.write(await file.read())
        for file in ['modul_invoice_important.csv', 'modul_invoice_paid_important.csv', 'modul_kostenkontrolle_buchungen_important.csv', 'modul_offer_important.csv', 'modul_project_important.csv']:
            file_path = f"temp/{file}"
            if file == "modul_invoice_important.csv":
                df_inv = process_invoice_csv(file_path)
                invoice = pd.read_csv(file_path, sep=';')
            elif file == "modul_invoice_paid_important.csv":
                df_paid = process_paid_csv(file_path, invoice)
            elif file == "modul_project_important.csv":
                df_project = process_project_csv(file_path)                
            elif file == "modul_offer_important.csv":
                df_offer = process_offer_csv(file_path)  
            elif file == "modul_kostenkontrolle_buchungen_important.csv":
                df_work = process_work_csv(file_path)
        
        # Step 2: Combine processed logs
        event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)

        invalid_timestamps = event_log[event_log['timestamp'].isna()]
        if not invalid_timestamps.empty:
            print("Invalid timestamps found:")
            print(invalid_timestamps)
        else:
            print("No invalid TMSMPPPS")

        event_log = pm.format_dataframe(
            event_log, case_id="project_id", activity_key="activity", 
            timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
        )
        # Step 3: Filter and discover the process model
        start_activities = pm.get_start_activities(event_log)
        #df_start = pm.filter_start_activities(event_log, ["offer create"])
        end_activities = pm.get_end_activities(event_log)
        df_end = pm.filter_end_activities(event_log, ["invoice paid"])  
        print(f"Start Activities: {start_activities}\n End Activites: {end_activities}\n")
        log = log_converter.apply(df_end)
        heu_net = heuristics_miner.apply_heu(log, parameters={heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5})

        # Step 4: Generate visualization

        # Heuristics Net
        if vis_type == "hnet":           
            gviz = hn_visualizer.apply(heu_net)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                hn_visualizer.save(gviz, temp_file.name)
                [os.remove(os.path.join('temp', f)) for f in os.listdir('temp') if os.path.isfile(os.path.join('temp', f))]
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"hn_model.{output_format}")
        
        # DFG
        if vis_type == "dfg":            
            dfg = dfg_discovery.apply(log)
            gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                dfg_visualization.save(gviz, temp_file.name)
                [os.remove(os.path.join('temp', f)) for f in os.listdir('temp') if os.path.isfile(os.path.join('temp', f))]
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"dfg_model.{output_format}")

        # BPMN
        if vis_type == "bpmn": 
            graph_path = f"temp/bpmn_graph.{output_format}"
            bpmn_model = pm.discover_bpmn_inductive(event_log)
            gviz = bpmn_visualizer.apply(bpmn_model)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                bpmn_visualizer.save(gviz, temp_file.name)
                [os.remove(os.path.join('temp', f)) for f in os.listdir('temp') if os.path.isfile(os.path.join('temp', f))]
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"bpmn_model.{output_format}")
        
        # Process Tree
        if vis_type == "pt": 
            graph_path = f"temp/pt_graph.{output_format}"
            process_tree = pm.discover_process_tree_inductive(event_log)
            gviz = pt_visualizer.apply(process_tree)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{output_format}") as temp_file:
                pt_visualizer.save(gviz, temp_file.name)
                [os.remove(os.path.join('temp', f)) for f in os.listdir('temp') if os.path.isfile(os.path.join('temp', f))]
                return FileResponse(temp_file.name, media_type=f"image/{output_format}", filename=f"pt_model.{output_format}")
        
    except Exception as e:
        logger.error(f"An error occurred: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.post("/chat")
async def chat(request: Request):
    body = await request.json()
    query_text = body.get("question")

    rag_results = db.similarity_search_with_score(query=query_text, k=10) if db is not None else []
    logger.info(f"SYSTEM Prompt: {SYSTEM_PROMPT}\n\n")
    #print("SCHEMA", schema_text)
    logger.info(f"RAG Context: {rag_results}\n\n")
    prompt = build_hybrid_prompt(
        user_query=query_text,
        rag_results=rag_results,
        schema_text=schema_text,
        few_shots=few_shots
    )
    logger.info(f"Final PROMPT: {prompt}\n\n")
    #print("Final Prompt:", prompt)
    response = await asyncio.to_thread(
        ollama.chat,
        model=OLLAMA_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ]
    )

    llm_output = response['message']['content']
    #print("\n=== RAW LLM OUTPUT ===")
    logger.info(f"=== RAW LLM OUTPUT ===:\n\n {llm_output}")
    #print(llm_output)

    # Step 4: Decide if it's code or text
    mode, content = route_llm_output(llm_output)

    if mode == "text":
        # Pure RAG answer → return directly
        #print("ONLY TEXT ANSWER DETECTED -------------")
        logger.info("ONLY TEXT ANSWER DETECTED -------------\n\n")
        
        async def text_stream_generator():
            answer = content
            # Stream the answer character by character for smooth UI experience
            for char in answer:
                yield f"data: {char}"
                await asyncio.sleep(0.05)
            yield "data: [DONE]\n\n"
    
        return StreamingResponse(
            text_stream_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )
    elif mode == "code":
        #print("ONLY CODE ANSWER DETECTED -------------")
        logger.info("ONLY CODE ANSWER DETECTED -------------\n\n")
        try:
            result = execute_generated_code(content)

            if not result["success"]:
                # Build a clean text message for the user
                error_text = (
                    "❌ Execution Error in Generated Code\n\n"
                    f"Error: {result['error']}\n\n"
                    f"Traceback:\n```\n{result['traceback']}\n```\n"
                    f"Generated Code:\n```python\n{result['executed_code']}\n```"
                )
        
                async def error_stream():
                    for char in error_text:
                        yield f"data: {char}"
                        await asyncio.sleep(0.05)
                    yield "data: [DONE]\n\n"
        
                return StreamingResponse(
                    error_stream(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "Connection": "keep-alive"}
                )
            #print("Result", result)
            logger.info(f"=== Code Executed, Results ===: {result['result']} \n\n")
            simple_text = format_result_for_user(query_text, result["result"])
            natural_text = llm_explain_result(query_text, simple_text)
            async def code_result_stream_generator():
                answer = natural_text
                
                # Stream the answer
                for char in answer:
                    yield f"data: {char}"
                    await asyncio.sleep(0.05)
                yield "data: [DONE]\n\n"
            
            return StreamingResponse(
                code_result_stream_generator(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                },
            )
        except Exception as e:
            return {"error": str(e), "generated_code": content}
    
    else:
        #print("Fallback streaming detected -------------")
        logger.info("Fallback streaming detected -------------\n\n")
        # Fallback to original streaming method if needed
        async def event_generator():
            try:
                # Get RAG results
                results = db.similarity_search_with_score(query=query_text, k=3) if db is not None else []
                schema_dict = {
                    "df_inv": list(df_inv_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
                    "df_paid": list(df_paid_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
                    "df_project": list(df_project_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
                    "df_offer": list(df_offer_1.dtypes.apply(lambda x: str(x)).to_dict().items()),
                    "df_work": list(df_work_1.dtypes.apply(lambda x: str(x)).to_dict().items())
                }
                schema_text_dynamic = json.dumps(schema_dict, indent=2)
                
                prompt = build_hybrid_prompt(
                    user_query=query_text,
                    rag_results=results,
                    schema_text=schema_text_dynamic,
                    few_shots=""
                )
                
                async with httpx.AsyncClient(timeout=None) as client:
                    async with client.stream(
                        "POST",
                        OLLAMA_URL,
                        json={"model": "llama3", "prompt": prompt, "stream": True, 
                              "options": {"keep_alive": "10m"}},
                    ) as response:
                        async for line in response.aiter_lines():
                            if line.strip():
                                try:
                                    data = json.loads(line)
                                    if "response" in data and not data.get("done", False):
                                        yield f"data: {data['response']}"
                                        await asyncio.sleep(0.05)
                                    elif data.get("done", False):
                                        yield "data: [DONE]\n\n"
                                except json.JSONDecodeError:
                                    continue
            except Exception as e:
                yield f"data: [ERROR] {str(e)}\n\n"
        
        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )


#@app.post("/chat")
#async def chat(request: Request):
#    body = await request.json()
#    query_text = body.get("question")
#
#    # Step 1: Search DB
#    results = db.similarity_search_with_score(query=query_text, k=10)
#    prompt = format_prompt(query_text, results)
#
#    # Step 2: Stream response from Ollama Docker
#    async def event_generator():
#        try:
#            async with httpx.AsyncClient(timeout=None) as client:
#                async with client.stream(
#                    "POST",
#                    OLLAMA_URL,
#                    json={"model": "llama3", "prompt": prompt, "stream": True, "options": {"keep_alive": "10m"}},
#                ) as response:
#                    async for line in response.aiter_lines():
#                        if line.strip():
#                            try:
#                                data = json.loads(line)
#                                if "response" in data and not data.get("done", False):
#                                    yield f"data: {data['response']}"
#                                    print(data['response'], end='', flush=True)
#                                    await asyncio.sleep(0.08)
#                                elif data.get("done", False):
#                                    yield "data: [DONE]\n\n"
#                            except json.JSONDecodeError:
#                                # If a malformed line arrives, skip it
#                                continue
#        except Exception as e:
#            print(f"Streaming error: {e}")
#            yield f"data: [ERROR] {str(e)}\n\n"
#
#    return StreamingResponse(
#        event_generator(),
#        media_type="text/event-stream",
#        headers={
#            "Cache-Control": "no-cache",
#            "Connection": "keep-alive",
#        },
#    )
    
@app.post("/generate_old")
async def generate(request: Request):
    body = await request.json()
    prompt = body.get("prompt", "")

    payload = {
        "model": "mistral:latest",
        "prompt": prompt,
        "stream": True
    }

    async def stream_ollama():
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("POST", OLLAMA_URL, json=payload) as response:
                async for line in response.aiter_lines():
                    if line:
                        try:
                            #print("OLLLAMAMAAAAAAAAAAAAAAAAAAAAAAAAAAA")
                            json_data = json.loads(line)
                            content = json_data.get("response", "")
                            yield content
                            await asyncio.sleep(0)  # Give control back to event loop
                        except json.JSONDecodeError:
                            continue

    return StreamingResponse(stream_ollama(), media_type="text/plain")

@app.post("/generate")
async def generate(request: Request):
    body = await request.json()
    prompt = body.get("prompt", "")

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": True
    }

    async def event_generator():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", OLLAMA_URL, json=payload) as response:
                    async for line in response.aiter_lines():
                        if line.strip():
                            try:
                                data = json.loads(line)
                                if "response" in data and not data.get("done", False):
                                    escaped_response = data['response'].replace('\n', '\\n')
                                    yield f"data: {escaped_response}\n\n"
                                    print(data['response'], end='', flush=True)
                                    #await asyncio.sleep(0.08)
                                elif data.get("done", False):
                                    yield "data: [DONE]\n\n"
                            except json.JSONDecodeError:
                                # Skip malformed lines
                                continue
        except Exception as e:
            print(f"Streaming error in /generate: {e}")
            yield f"data: [ERROR] {str(e)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )

@app.get("/pm-db/perspectives/")
async def list_pm_perspectives():
    """List process perspectives from the latest onboarding artifact."""
    try:
        perspectives = perspective_eventlog.list_perspectives_summary()
    except Exception as exc:
        logger.error(f"Failed to load perspectives artifact: {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    legacy = {
        "perspective_id": "legacy_client_c",
        "label": "Client C (legacy MySQL)",
        "software_partner": "client_c",
        "case_id_column": "project_id",
        "case_id_label": "Projektnummer",
        "anchor_table": None,
        "activity_table_count": 5,
        "coverage": 5,
        "confidence": 1.0,
        "detection_method": "legacy",
    }
    return {"perspectives": [legacy, *perspectives]}


# Cache of real start/end activities per perspective so dropdown population
# doesn't rebuild the event log on every perspective switch.
_PERSPECTIVE_ACTIVITY_CACHE: Dict[str, Dict[str, List[str]]] = {}

# Event log cache for unfiltered (no date range) requests.  Keyed by
# perspective_id.  Only populated by _build_log_for_perspective when both
# start_date and end_date are None so we never cache a partial slice.
_EVENT_LOG_CACHE: Dict[str, Any] = {}


def _compute_perspective_activities(perspective_id: str) -> Dict[str, List[str]]:
    """Build the event log for a perspective and return the activities that
    actually appear as case starts and case ends (via pm4py).

    Returning only real start/end activities prevents the frontend from
    offering an activity that never starts/ends a case — which would produce
    an empty filtered log and a very slow, empty visualization.
    """
    log = _build_log_for_perspective(perspective_id, None, None)
    if log is None:
        return {"start_activities": [], "end_activities": [], "all_activities": []}

    start_map = pm.get_start_activities(log) or {}
    end_map = pm.get_end_activities(log) or {}

    # pm4py returns {activity: count}; sort by count desc for better UX.
    start_sorted = [a for a, _ in sorted(start_map.items(), key=lambda kv: kv[1], reverse=True)]
    end_sorted = [a for a, _ in sorted(end_map.items(), key=lambda kv: kv[1], reverse=True)]

    # Keep a union list too in case callers still want all activities.
    all_acts = list(dict.fromkeys([*start_sorted, *end_sorted]))

    return {
        "start_activities": start_sorted,
        "end_activities": end_sorted,
        "all_activities": all_acts,
    }


@app.get("/pm-db/perspectives/{perspective_id}/activities")
async def list_perspective_activities(perspective_id: str, refresh: bool = False):
    """Return start/end activity options for the given perspective.

    Only activities that actually start or end at least one case are returned,
    computed via ``pm.get_start_activities`` / ``pm.get_end_activities`` on
    the built event log. Results are cached per perspective; pass
    ``?refresh=true`` to force recomputation.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")

    if not refresh and perspective_id in _PERSPECTIVE_ACTIVITY_CACHE:
        cached = _PERSPECTIVE_ACTIVITY_CACHE[perspective_id]
        return {
            "perspective_id": perspective_id,
            **cached,
            # Back-compat: older frontends read `activities`.
            "activities": cached.get("all_activities", []),
            "cached": True,
        }

    try:
        computed = _compute_perspective_activities(perspective_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"Failed to compute activities for '{perspective_id}': {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # Only cache non-empty results: an empty list usually means the event log
    # was momentarily unavailable (DB hiccup, legacy MySQL pipeline failure,
    # transient empty fetch). Caching that pins the dropdown to empty until
    # the process restarts.
    if computed.get("start_activities") or computed.get("end_activities"):
        _PERSPECTIVE_ACTIVITY_CACHE[perspective_id] = computed
    return {
        "perspective_id": perspective_id,
        **computed,
        "activities": computed.get("all_activities", []),
        "cached": False,
    }


@app.get("/pm-db/perspectives/{perspective_id}/case-ids")
async def list_perspective_case_ids(
    perspective_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: int = 5000,
):
    """Return the distinct case IDs (project IDs) present in the event log
    for the given perspective and optional date range.

    Used by the in-graph "case" dropdown so the user can drill the process
    map down to a single case (or a few) instead of the merged fishnet.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")

    try:
        log = _build_log_for_perspective(perspective_id, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"Failed to load case IDs for '{perspective_id}': {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if log is None:
        return {"perspective_id": perspective_id, "case_ids": [], "total": 0, "truncated": False}

    df = pm.convert_to_dataframe(log) if not isinstance(log, pd.DataFrame) else log
    case_col = "case:concept:name" if "case:concept:name" in df.columns else "project_id"

    # Order cases by most-recent activity so the freshest projects appear first.
    ts_col = "time:timestamp" if "time:timestamp" in df.columns else "timestamp"
    if ts_col in df.columns:
        # Exclude rows with unparseable timestamps so cases that consist
        # entirely of NaT events (broken source dates) don't end up in the
        # dropdown — selecting them used to produce an empty Gantt chart.
        df = df[df[ts_col].notna()]
        ordered = (
            df.groupby(case_col)[ts_col].max().sort_values(ascending=False).index.astype(str).tolist()
        )
    else:
        ordered = df[case_col].astype(str).drop_duplicates().tolist()

    total = len(ordered)
    truncated = total > limit
    return {
        "perspective_id": perspective_id,
        "case_ids": ordered[:limit],
        "total": total,
        "truncated": truncated,
    }


def _perspective_dataframe(perspective_id: str, start_date, end_date):
    """Shared helper: build the (date-filtered) event log for a perspective and
    return it as a tidy DataFrame with normalised column names.

    Returns ``(df, case_col, act_col, ts_col)`` or ``(None, …)`` when empty.
    """
    log = _build_log_for_perspective(perspective_id, start_date, end_date)
    if log is None:
        return None, None, None, None
    df = pm.convert_to_dataframe(log) if not isinstance(log, pd.DataFrame) else log
    case_col = "case:concept:name" if "case:concept:name" in df.columns else "project_id"
    act_col = "concept:name" if "concept:name" in df.columns else "activity"
    ts_col = "time:timestamp" if "time:timestamp" in df.columns else "timestamp"
    if ts_col in df.columns:
        df = df[df[ts_col].notna()]
    return df, case_col, act_col, ts_col


@app.get("/pm-db/perspectives/{perspective_id}/transition-cases")
async def list_transition_cases(
    perspective_id: str,
    from_activity: str,
    to_activity: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: int = 500,
):
    """Cases whose trace contains ``from_activity`` *directly followed by*
    ``to_activity`` — i.e. the cases flowing through one edge of the process
    map. Powers the click-an-arrow drilldown.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")
    try:
        df, case_col, act_col, ts_col = _perspective_dataframe(perspective_id, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"transition-cases failed for '{perspective_id}': {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if df is None or df.empty:
        return {"perspective_id": perspective_id, "from": from_activity, "to": to_activity,
                "case_ids": [], "total_cases": 0, "total_transitions": 0, "truncated": False}

    df = df.sort_values([case_col, ts_col])
    df["__next"] = df.groupby(case_col, sort=False)[act_col].shift(-1)
    mask = (df[act_col] == from_activity) & (df["__next"] == to_activity)
    matched = df.loc[mask, case_col].astype(str)
    total_transitions = int(mask.sum())
    case_ids = matched.drop_duplicates().tolist()
    total_cases = len(case_ids)
    return {
        "perspective_id": perspective_id,
        "from": from_activity,
        "to": to_activity,
        "case_ids": case_ids[:limit],
        "total_cases": total_cases,
        "total_transitions": total_transitions,
        "truncated": total_cases > limit,
    }


@app.get("/pm-db/perspectives/{perspective_id}/boundary-cases")
async def list_boundary_cases(
    perspective_id: str,
    activity: str,
    boundary: str = "start",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: int = 500,
):
    """Cases whose trace *starts* (boundary=start) or *ends* (boundary=end)
    with ``activity`` — powers clicking the green start / orange end connector
    arrows on the process map.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")
    if boundary not in ("start", "end"):
        raise HTTPException(status_code=400, detail="boundary must be 'start' or 'end'")
    try:
        df, case_col, act_col, ts_col = _perspective_dataframe(perspective_id, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"boundary-cases failed for '{perspective_id}': {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if df is None or df.empty:
        return {"perspective_id": perspective_id, "activity": activity, "boundary": boundary,
                "case_ids": [], "total_cases": 0, "truncated": False}

    df = df.sort_values([case_col, ts_col])
    keep = "first" if boundary == "start" else "last"
    boundary_rows = df.drop_duplicates(case_col, keep=keep)
    matched = boundary_rows.loc[boundary_rows[act_col] == activity, case_col].astype(str)
    case_ids = matched.drop_duplicates().tolist()
    total_cases = len(case_ids)
    return {
        "perspective_id": perspective_id,
        "activity": activity,
        "boundary": boundary,
        "case_ids": case_ids[:limit],
        "total_cases": total_cases,
        "truncated": total_cases > limit,
    }


@app.get("/pm-db/perspectives/{perspective_id}/activity-events")
async def list_activity_events(
    perspective_id: str,
    activity: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: int = 500,
):
    """Events that passed through a given activity (one node of the process
    map): ``[{case_id, timestamp}]`` plus totals. Powers the click-a-box
    drilldown.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")
    try:
        df, case_col, act_col, ts_col = _perspective_dataframe(perspective_id, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"activity-events failed for '{perspective_id}': {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if df is None or df.empty:
        return {"perspective_id": perspective_id, "activity": activity,
                "events": [], "total_events": 0, "total_cases": 0, "truncated": False}

    sub = df[df[act_col] == activity].sort_values(ts_col)
    total_events = len(sub)
    total_cases = int(sub[case_col].nunique())
    events = [
        {
            "case_id": str(r[case_col]),
            "timestamp": r[ts_col].isoformat() if hasattr(r[ts_col], "isoformat") else str(r[ts_col]),
        }
        for _, r in sub.head(limit).iterrows()
    ]
    return {
        "perspective_id": perspective_id,
        "activity": activity,
        "events": events,
        "total_events": total_events,
        "total_cases": total_cases,
        "truncated": total_events > limit,
    }


class ReportRequest(BaseModel):
    perspective_id: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    # When false, skip Postgres BI aggregates (faster, smaller bundle).
    include_bi: bool = True
    # When true, stream an LLM-generated narrative instead of returning JSON.
    stream_narrative: bool = False
    # Output language for the narrative: "de" (default) or "en".
    language: Optional[str] = "de"
    # "simple" → plain-language consultant report for non-technical owners.
    # Anything else (or None) → detailed analyst report (legacy default).
    # `audience` is kept for backward compatibility but currently unused.
    audience: Optional[str] = None
    mode: Optional[str] = None


class BiReportRequest(BaseModel):
    language: Optional[str] = "de"
    # Which BI sub-tab is active: 0=Finance, 1=Clients, 2=Coworkers, 3=Material, 4=Sales, -1=all
    bi_sub_tab: int = -1


class ClientBBiReportRequest(BaseModel):
    """Client B has no PM data — this endpoint produces a BI-only narrative
    sourced from the Client B Firebird BI service (port 8005)."""
    language: Optional[str] = "de"
    # Which Client B BI sub-tab is active:
    # 0=Finance, 1=Clients & Projects, 2=Coworkers, 3=Materials, -1=all
    bi_sub_tab: int = -1
    # Accepted for frontend compatibility (simple/detailed); currently unused.
    audience: Optional[str] = None
    mode: Optional[str] = None


def _build_log_for_perspective(perspective_id: str, start_date: Optional[str], end_date: Optional[str]):
    """Build a pm4py log for the given perspective id, honouring optional date filters.

    Unfiltered (no date range) logs are kept in _EVENT_LOG_CACHE so that the
    /activities and /case-ids endpoints served right after startup don't each
    rebuild the same event log from the database independently.
    """
    use_cache = not start_date and not end_date
    if use_cache and perspective_id in _EVENT_LOG_CACHE:
        return _EVENT_LOG_CACHE[perspective_id]

    use_legacy = (not perspective_id) or perspective_id == "legacy_client_c"
    if use_legacy:
        df_inv = process_invoice_db(load_table_to_dataframe("modul_invoice_important"))
        invoice = load_table_to_dataframe("modul_invoice_important")
        df_paid = process_paid_db(load_table_to_dataframe("modul_invoice_paid_important"), invoice)
        df_project = process_project_db(load_table_to_dataframe("modul_project_important"))
        df_offer = process_offer_db(load_table_to_dataframe("modul_offer_important"))
        df_work = process_work_db(load_table_to_dataframe("modul_kostenkontrolle_buchungen_important"))
        event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)
    else:
        event_log = perspective_eventlog.build_event_log(perspective_id)

    if event_log.empty:
        return None

    event_log = pm.format_dataframe(
        event_log,
        case_id="project_id",
        activity_key="activity",
        timestamp_key="timestamp",
        timest_format="%Y-%m-%d %H:%M:%S%z",
    )

    if start_date:
        sd = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=pytz.UTC)
        event_log = event_log[event_log["time:timestamp"] >= sd]
    if end_date:
        ed = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=pytz.UTC)
        event_log = event_log[event_log["time:timestamp"] <= ed]

    built = log_converter.apply(event_log)

    if use_cache:
        _EVENT_LOG_CACHE[perspective_id] = built

    return built


@app.post("/pm-report/")
async def pm_report(req: ReportRequest):
    """Build (or load cached) the full PM + BI report bundle for a perspective.

    Returns JSON with the bundle; when ``stream_narrative`` is true, streams
    an LLM-generated German markdown narrative (Ollama) built from the bundle.
    """
    try:
        log = _build_log_for_perspective(req.perspective_id, req.start_date, req.end_date)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        logger.error(f"Failed to build log for perspective '{req.perspective_id}': {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

    if log is None or len(log) == 0:
        raise HTTPException(status_code=404, detail="Empty event log — nothing to report.")

    try:
        heu_net = heuristics_miner.apply_heu(
            log,
            parameters={
                heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5
            },
        )
    except Exception as e:
        logger.warning(f"Heuristics miner failed; continuing without heu_net: {e}")
        heu_net = None

    # Source-table data-quality checks only make sense for Postgres-backed
    # (Client A) perspectives — build_report_bundle's default
    # include_source_dq=True unconditionally opens a Postgres connection,
    # which doesn't exist for Client B (Firebird) or Client C (MySQL).
    _pid = req.perspective_id or ""
    _is_postgres_perspective = not (
        _pid == "legacy_client_c" or _pid.startswith("pm_client_c_") or _pid.startswith("pm_client_b_")
    )

    bundle = _report_bundle.build_report_bundle(
        perspective_id=req.perspective_id,
        log=log,
        heu_net=heu_net,
        include_source_dq=_is_postgres_perspective,
        include_bi=req.include_bi,
    )

    run_id = _artifacts_mod.new_run_id()
    try:
        _report_bundle.persist_report(run_id, req.perspective_id, bundle)
    except Exception as e:
        logger.warning(f"Failed to persist report bundle: {e}")

    if not req.stream_narrative:
        return JSONResponse(content={"run_id": run_id, "bundle": bundle})

    prompt = build_report_prompt(
        bundle,
        language=(req.language or "de"),
        mode=req.mode,
    )
    if _USING_CLOUD_LLM:
        return StreamingResponse(
            stream_cloud_narrative(prompt, options=_OLLAMA_REPORT_OPTIONS),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    payload = {
        "model":      OLLAMA_MODEL,
        "prompt":     prompt,
        "stream":     True,
        "keep_alive": _OLLAMA_KEEP_ALIVE,
        "options":    _OLLAMA_REPORT_OPTIONS,
    }

    async def narrative_stream():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", OLLAMA_URL, json=payload) as resp:
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if data.get("done"):
                            yield "data: [DONE]\n\n"
                            break
                        chunk = data.get("response", "")
                        if chunk:
                            yield f"data: {chunk.replace(chr(10), chr(92) + 'n')}\n\n"
        except Exception as exc:
            logger.error(f"LLM narrative stream failed: {exc}")
            yield f"data: [ERROR] {exc}\n\n"

    return StreamingResponse(
        narrative_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/bi-report/")
async def bi_report(req: BiReportRequest):
    """Fetch live data from the BI service and stream an LLM-generated BI report."""
    bi_data: Dict[str, Any] = {}

    async def _fetch(client: httpx.AsyncClient, path: str):
        try:
            r = await client.get(f"{BI_SERVICE_URL}{path}", timeout=15)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            logger.warning(f"BI service fetch failed for {path}: {exc}")
            return []

    async with httpx.AsyncClient() as client:
        sub = req.bi_sub_tab
        tasks: Dict[str, Any] = {}
        if sub in (-1, 0):
            tasks["invoices"] = _fetch(client, "/finance/invoices")
            tasks["salaries"] = _fetch(client, "/finance/salaries?sortAsc=true")
            tasks["liabilities"] = _fetch(client, "/finance/liabilities?sortAsc=true")
        if sub in (-1, 1):
            tasks["clients"] = _fetch(client, "/clients/?fetchProjects=true")
        if sub in (-1, 2):
            tasks["teams"] = _fetch(client, "/coworker/teams")
        if sub in (-1, 3):
            tasks["mat_projects"] = _fetch(client, "/material/projects")
            tasks["procurement"] = _fetch(client, "/material/procurement")
            tasks["suppliers"] = _fetch(client, "/material/suppliers")
            tasks["ratio_by_year"] = _fetch(client, "/material/ratio-by-year")
        if sub in (-1, 4):
            tasks["sales_clients"] = _fetch(client, "/clients/?fetchProjects=true")

        results = dict(zip(tasks.keys(), await asyncio.gather(*tasks.values())))

    if sub in (-1, 0):
        bi_data["finance"] = {
            "invoices": results.get("invoices", []),
            "salaries": results.get("salaries", []),
            "liabilities": results.get("liabilities", []),
        }
    if sub in (-1, 1):
        bi_data["clients"] = {"clients": results.get("clients", [])}
    if sub in (-1, 2):
        bi_data["coworkers"] = {"teams": results.get("teams", [])}
    if sub in (-1, 3):
        bi_data["material"] = {
            "projects": results.get("mat_projects", []),
            "procurement": results.get("procurement", []),
            "suppliers": results.get("suppliers", []),
            "ratio_by_year": results.get("ratio_by_year", []),
        }
    if sub in (-1, 4):
        bi_data["sales"] = {"clients": results.get("sales_clients", [])}

    prompt = build_bi_report_prompt(bi_data, language=(req.language or "de"), bi_sub_tab=req.bi_sub_tab)

    if _USING_CLOUD_LLM:
        return StreamingResponse(
            stream_cloud_narrative(prompt, options=_OLLAMA_REPORT_OPTIONS),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    payload = {
        "model":      OLLAMA_MODEL,
        "prompt":     prompt,
        "stream":     True,
        "keep_alive": _OLLAMA_KEEP_ALIVE,
        "options":    _OLLAMA_REPORT_OPTIONS,
    }

    async def narrative_stream():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", OLLAMA_URL, json=payload) as resp:
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if data.get("done"):
                            yield "data: [DONE]\n\n"
                            break
                        chunk = data.get("response", "")
                        if chunk:
                            yield f"data: {chunk.replace(chr(10), chr(92) + 'n')}\n\n"
        except Exception as exc:
            logger.error(f"BI report stream failed: {exc}")
            yield f"data: [ERROR] {exc}\n\n"

    return StreamingResponse(
        narrative_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/client-b-bi-report/")
async def client_b_bi_report(req: ClientBBiReportRequest):
    """Stream an LLM-generated BI narrative built from the Client B Firebird
    BI service (port 8005). The Client B backend has no PM dimension, so this
    is the equivalent of /pm-report/ for Client B users."""
    bi_data: Dict[str, Any] = {}

    async def _fetch(client: httpx.AsyncClient, path: str, timeout: float = 30.0):
        try:
            r = await client.get(f"{BI_CLIENT_B_URL}{path}", timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            logger.warning(f"Client B BI fetch failed for {path}: {exc}")
            return []

    sub = req.bi_sub_tab
    async with httpx.AsyncClient() as client:
        tasks: Dict[str, Any] = {}
        if sub in (-1, 0):  # Finance
            tasks["invoices"]    = _fetch(client, "/finance/invoices")
            tasks["labour"]      = _fetch(client, "/finance/labour")
            tasks["liabilities"] = _fetch(client, "/finance/liabilities")
        if sub in (-1, 1):  # Clients & Projects — /clients/ is slow (~2½ min)
            tasks["clients"]  = _fetch(client, "/clients/",  timeout=240.0)
            tasks["orders"]   = _fetch(client, "/orders/",   timeout=60.0)
            tasks["projects"] = _fetch(client, "/projects/", timeout=60.0)
        if sub in (-1, 2):  # Coworkers
            tasks["planning"] = _fetch(client, "/coworkers/planning")
            tasks["time"]     = _fetch(client, "/coworkers/time")
        if sub in (-1, 3):  # Materials
            tasks["mat_monthly"] = _fetch(client, "/materials/monthly")
            tasks["mat_top"]     = _fetch(client, "/materials/top")
            tasks["mat_by_type"] = _fetch(client, "/materials/by-type")
            tasks["mat_stock"]   = _fetch(client, "/materials/stock")

        results = dict(zip(tasks.keys(), await asyncio.gather(*tasks.values())))

    if sub in (-1, 0):
        bi_data["finance"] = {
            "invoices":    results.get("invoices", []),
            "labour":      results.get("labour", []),
            "liabilities": results.get("liabilities", []),
        }
    if sub in (-1, 1):
        bi_data["clients"] = {
            "clients":  results.get("clients", []),
            "orders":   results.get("orders", []),
            "projects": results.get("projects", []),
        }
    if sub in (-1, 2):
        bi_data["coworkers"] = {
            "planning": results.get("planning", []),
            "time":     results.get("time", []),
        }
    if sub in (-1, 3):
        bi_data["materials"] = {
            "monthly": results.get("mat_monthly", []),
            "top":     results.get("mat_top", []),
            "by_type": results.get("mat_by_type", []),
            "stock":   results.get("mat_stock", []),
        }

    prompt = build_client_b_bi_report_prompt(
        bi_data,
        language=(req.language or "de"),
        bi_sub_tab=req.bi_sub_tab,
    )

    if _USING_CLOUD_LLM:
        return StreamingResponse(
            stream_cloud_narrative(prompt, options=_OLLAMA_REPORT_OPTIONS),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    payload = {
        "model":      OLLAMA_MODEL,
        "prompt":     prompt,
        "stream":     True,
        "keep_alive": _OLLAMA_KEEP_ALIVE,
        "options":    _OLLAMA_REPORT_OPTIONS,
    }

    async def narrative_stream():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", OLLAMA_URL, json=payload) as resp:
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if data.get("done"):
                            yield "data: [DONE]\n\n"
                            break
                        chunk = data.get("response", "")
                        if chunk:
                            yield f"data: {chunk.replace(chr(10), chr(92) + 'n')}\n\n"
        except Exception as exc:
            logger.error(f"Client B BI report stream failed: {exc}")
            yield f"data: [ERROR] {exc}\n\n"

    return StreamingResponse(
        narrative_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/pm-bi-overview/")
async def pm_bi_overview(
    perspective_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    top_n: int = 10,
):
    """Plot-ready BI snapshot for the Overview page's "BI Overview" tab.

    Reads the most recent ``report_<perspective_id>.json`` artifact (produced
    by /pm-report/ or onboarding) and reshapes it into a compact,
    Plotly-friendly payload. ``start_date`` / ``end_date`` only narrow the
    monthly throughput series — the rest of the bundle is a snapshot from the
    last bundle build and is returned as-is.
    """
    if not perspective_id:
        raise HTTPException(status_code=400, detail="perspective_id is required")

    bundle = _report_bundle.latest_report(perspective_id)
    if bundle is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No report bundle found for perspective '{perspective_id}'. "
                "Click 'Bericht erstellen' once to generate one, or run onboarding."
            ),
        )

    overview = bundle.get("overview", {}) or {}
    case_kpis = bundle.get("case_kpis", {}) or {}
    activity_kpis = bundle.get("activity_kpis", {}) or {}
    variants = bundle.get("variants", {}) or {}
    bi = bundle.get("bi", {}) or {}

    # KPI cards.
    kpis = [
        {"key": "totalCases", "value": overview.get("total_cases", 0)},
        {"key": "totalEvents", "value": overview.get("total_events", 0)},
        {"key": "nActivities", "value": overview.get("n_activities", 0)},
        {"key": "nVariants", "value": overview.get("n_variants", 0)},
        {"key": "avgCaseDurationDays", "value": case_kpis.get("avg_case_duration_days", 0)},
        {"key": "medianCaseDurationDays", "value": case_kpis.get("median_case_duration_days", 0)},
        {"key": "p95CaseDurationDays", "value": case_kpis.get("p95_case_duration_days", 0)},
        {"key": "reworkRate", "value": variants.get("rework_rate", 0)},
    ]

    # Case-duration summary as a small bar (min/median/avg/p95/max).
    case_duration_summary = [
        {"label": "min", "days": case_kpis.get("min_case_duration_days", 0) or 0},
        {"label": "median", "days": case_kpis.get("median_case_duration_days", 0) or 0},
        {"label": "avg", "days": case_kpis.get("avg_case_duration_days", 0) or 0},
        {"label": "p95", "days": case_kpis.get("p95_case_duration_days", 0) or 0},
        {"label": "max", "days": case_kpis.get("max_case_duration_days", 0) or 0},
    ]

    # Top-N activity frequency.
    freqs = activity_kpis.get("activity_frequencies", {}) or {}
    activity_top = sorted(freqs.items(), key=lambda kv: kv[1] or 0, reverse=True)[:top_n]
    activity_frequency = [{"activity": a, "count": c} for a, c in activity_top]

    # Top-N waiting times by mean_days.
    wts = activity_kpis.get("waiting_time_summary", {}) or {}
    wt_items = []
    for act, info in wts.items():
        if not isinstance(info, dict):
            continue
        wt_items.append({
            "activity": act,
            "mean_days": info.get("mean_days", 0) or 0,
            "median_days": info.get("median_days", 0) or 0,
            "max_days": info.get("max_days", 0) or 0,
            "n_transitions": info.get("n_transitions", 0) or 0,
        })
    wt_items.sort(key=lambda r: r["mean_days"], reverse=True)
    waiting_time_top = wt_items[:top_n]

    # Throughput monthly — optionally filter to the user's date range.
    throughput_raw = bundle.get("throughput_monthly", {}) or {}
    def _ym_in_range(ym: str) -> bool:
        try:
            y, m = ym.split("-")
            ym_dt = datetime(int(y), int(m), 1)
        except Exception:
            return False
        if start_date:
            try:
                if ym_dt < datetime.strptime(start_date, "%Y-%m-%d").replace(day=1):
                    return False
            except Exception:
                pass
        if end_date:
            try:
                if ym_dt > datetime.strptime(end_date, "%Y-%m-%d").replace(day=1):
                    return False
            except Exception:
                pass
        return True

    throughput_monthly = [
        {"month": ym, "events": cnt}
        for ym, cnt in sorted(throughput_raw.items())
        if _ym_in_range(ym)
    ]

    # Variants — small bar of "case count per top variant" (variant index 1..N).
    top_variants = variants.get("top_variants", []) or []
    variant_counts = [
        {
            "rank": i + 1,
            "cases": (v.get("count") if isinstance(v, dict) else None) or 0,
            "length": len(v.get("variant", [])) if isinstance(v, dict) else 0,
        }
        for i, v in enumerate(top_variants[:top_n])
    ]

    # BI per-table — keep it slim (table, row_count, top measure label+sum).
    per_table = bi.get("per_table", []) or []
    bi_tables = []
    for row in per_table:
        if not isinstance(row, dict):
            continue
        measures = row.get("measures") or []
        top_measure = None
        if measures:
            top_measure = max(
                measures,
                key=lambda m: abs((m.get("sum") or 0) if isinstance(m, dict) else 0),
            )
        bi_tables.append({
            "table": row.get("table"),
            "row_count": row.get("row_count", 0),
            "top_measure_label": (top_measure or {}).get("label") if top_measure else None,
            "top_measure_sum": (top_measure or {}).get("sum") if top_measure else None,
        })
    bi_tables.sort(key=lambda r: r.get("row_count") or 0, reverse=True)

    return {
        "perspective_id": perspective_id,
        "generated_at": bundle.get("generated_at"),
        "kpis": kpis,
        "case_duration_summary": case_duration_summary,
        "activity_frequency": activity_frequency,
        "waiting_time_top": waiting_time_top,
        "throughput_monthly": throughput_monthly,
        "variants_top": variant_counts,
        "bi_tables": bi_tables[:top_n],
        "bi_totals": bi.get("totals", {}),
    }


@app.post("/pm-db-visualization/")
async def process_mining_db(request: RequestModel):
    """
    Fetches 5 tables from MySQL, processes them, and generates a graph.

    Args:
    - output_format: Output file format ('png' or 'svg' or 'jpg').

    Returns:
    - FileResponse: Path to the generated graph file.
    """
    if request.output_format not in ["png", "svg", "jpg"]:
        raise HTTPException(status_code=400, detail="Invalid output format. Choose 'png' or 'svg' or 'jpg'.")

    if request.vis_type not in ["hnet", "dfg", "bpmn", "pt"]:
        raise HTTPException(status_code=400, detail="Invalid model type. Choose 'hnet', 'dfg', 'bpmn' or 'pt'.")

    try:
        use_legacy = (
            not request.perspective_id
            or request.perspective_id == "legacy_client_c"
        )
        logger.debug(f"Output format requested: {request.output_format}")
        logger.debug(f"VisType requested: {request.vis_type}")

        if use_legacy:
            logger.info("Starting process mining from MySQL database (legacy Client C)")
            df_inv = process_invoice_db(load_table_to_dataframe("modul_invoice_important"))
            invoice = load_table_to_dataframe("modul_invoice_important")
            df_paid = process_paid_db(load_table_to_dataframe("modul_invoice_paid_important"), invoice)
            df_project = process_project_db(load_table_to_dataframe("modul_project_important"))
            df_offer = process_offer_db(load_table_to_dataframe("modul_offer_important"))
            df_work = process_work_db(load_table_to_dataframe("modul_kostenkontrolle_buchungen_important"))
            event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)
        else:
            logger.info(
                f"Starting process mining from PostgreSQL via perspective '{request.perspective_id}'"
            )
            try:
                event_log = perspective_eventlog.build_event_log(request.perspective_id)
            except ValueError as _perr:
                raise HTTPException(status_code=404, detail=str(_perr)) from _perr
            if event_log.empty:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Perspective '{request.perspective_id}' produced an empty event log "
                        "(no rows found in the referenced tables)."
                    ),
                )

        event_log = pm.format_dataframe(
            event_log, case_id="project_id", activity_key="activity",
            timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
        )

        # Drop events whose timestamp couldn't be parsed (NULL / '0000-00-00'
        # / malformed dates in the source MySQL rows turn into NaT here).
        # Keeping them produces "NaT" string isoformats which crash the
        # frontend timeline and silently empty the miner output for cases
        # whose only events are invalid (e.g. legacy cases 40825/40826).
        before_nat = len(event_log)
        event_log = event_log[event_log["time:timestamp"].notna()]
        dropped_nat = before_nat - len(event_log)
        if dropped_nat:
            logger.info(f"Dropped {dropped_nat} events with invalid/NaT timestamps")

        print("LENGTH of EVENTLOG Before date filter----", len(event_log))
        if request.start_date:
            print("START DATE SPECIFIED -**************************")
            start_date = datetime.strptime(request.start_date, "%Y-%m-%d")
            start_date = start_date.replace(tzinfo=pytz.UTC) 
            print("converted startdate format---", start_date)
            event_log = event_log[event_log['time:timestamp'] >= start_date]
        
        if request.end_date:
            print("END DATE SPECIFIED -**************************")
            end_date = datetime.strptime(request.end_date, "%Y-%m-%d")
            end_date = end_date.replace(tzinfo=pytz.UTC) 
            print("converted enddate format---", end_date)
            event_log = event_log[event_log['time:timestamp'] <= end_date]
        print("LENGTH of EVENTLOG AFTER date filter----", len(event_log))

        # Optional case-ID restriction (driven by the in-graph dropdown).
        case_events: List[Dict[str, Any]] = []
        single_case = False
        if request.case_ids:
            wanted = {str(cid) for cid in request.case_ids if cid is not None}
            if wanted:
                event_log = event_log[
                    event_log["case:concept:name"].astype(str).isin(wanted)
                ]
                print("LENGTH of EVENTLOG AFTER case_id filter----", len(event_log))
                if event_log.empty:
                    raise HTTPException(
                        status_code=404,
                        detail=(
                            "No events found for the selected case IDs in the chosen date range."
                        ),
                    )

                single_case = len(wanted) == 1
                if single_case:
                    # Build the per-case timeline payload the frontend renders
                    # in place of the merged process graph for single-case drilldown.
                    el_valid = event_log[event_log["time:timestamp"].notna()].copy()
                    el_sorted = el_valid.sort_values("time:timestamp").reset_index(drop=True)
                    logger.info(
                        "Single-case drilldown for %s: %d total rows, %d with valid timestamps",
                        next(iter(wanted)), len(event_log), len(el_sorted),
                    )
                    if el_sorted.empty:
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                f"Case '{next(iter(wanted))}' has no events with valid timestamps "
                                "in the source data. Cannot render a timeline."
                            ),
                        )
                    timestamps_seq = el_sorted["time:timestamp"].tolist()
                    activities_seq = el_sorted["concept:name"].astype(str).tolist()
                    for i, (act, ts) in enumerate(zip(activities_seq, timestamps_seq)):
                        next_ts = timestamps_seq[i + 1] if i + 1 < len(timestamps_seq) else ts
                        ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
                        next_iso = next_ts.isoformat() if hasattr(next_ts, "isoformat") else str(next_ts)
                        case_events.append({
                            "step": i + 1,
                            "activity": act,
                            "timestamp": ts_iso,
                            "next_timestamp": next_iso,
                        })

                    # Safety net: a hnet/pt of one trace is messy and uninformative.
                    # DFG of a single trace is a clean linear chain (with self-loops
                    # only when an activity legitimately repeats), which matches
                    # the user's mental model when drilling into one case.
                    if request.vis_type in ("hnet", "pt"):
                        request.vis_type = "dfg"

        # Filter the event log for start and end activities
        start_activities = pm.get_start_activities(event_log)
        end_activities = pm.get_end_activities(event_log)
        logger.debug(f"Start Activities: {start_activities}")
        logger.debug(f"End Activities: {end_activities}")

        # When the user has drilled down to specific case IDs, the global
        # start/end activity filter is meaningless — every selected case has
        # exactly one natural start and one natural end. Honouring the
        # global filter here would silently empty the log whenever the picked
        # case doesn't happen to start/end with the activity left in the
        # toolbar, which is why "some case IDs in the dropdown produced no
        # graph". Treat case-ID selection as an override.
        case_drilldown = bool(request.case_ids)
        # `case_events` and `single_case` were computed earlier (right after
        # the case-ID filter was applied); reuse them for the response payload.

        # Apply activity filters
        if (not case_drilldown) and request.start_activity and request.start_activity.lower() != "all":
            print("START ACT SPECIFIED -**************************")
            df_start = pm.filter_start_activities(event_log, [request.start_activity])
        else:
            print("START ACT NOTTT SPECIFIED -**************************")
            df_start = pm.filter_start_activities(event_log, start_activities)

        if (not case_drilldown) and request.end_activity and request.end_activity.lower() != "all":
            print("END ACT SPECIFIED -**************************")
            df_end = pm.filter_end_activities(df_start, [request.end_activity])
        else:
            print("END ACT NOTT SPECIFIED -**************************")
            df_end = pm.filter_end_activities(df_start, end_activities)

        if df_end is None or len(df_end) == 0:
            detail = (
                "No events remain after filtering. "
                "Try clearing the start/end activity filters or selecting a different case."
            )
            raise HTTPException(status_code=422, detail=detail)
        

        #df_start = pm.filter_start_activities(event_log, ["offer create"])
        #df_end = pm.filter_end_activities(df_start, ["invoice paid"])    #df_start event_log
        
    #    logger.debug(f"Complete Event Log: {event_log}")
    #    logger.debug(f"Start Activities in df_start: {df_start}")
    #    logger.debug(f"End Activities in df_end: {df_end}")

    #    event_log.to_csv("event_log.csv", index=False)
    #    print("Event log saved as complete_event_log.csv")

    #    df_result_no_start = event_log[~event_log['@@index'].isin(df_start['@@index'])]
    #    unique_no_start = df_result_no_start["project_id"].nunique()
    #    logger.debug(f"Number of events which doesnt have OfferCreate: {unique_no_start}")
    #    count_inv_paid = df_result_no_start.loc[df_result_no_start["activity"]=="invoice paid", 'project_id'].nunique()
    #    df_result_no_start.to_csv("filtered_log_start.csv", index=False)
        #count_inv_paid = (df_result_no_start["activity"] == "invoice paid").sum()
   #     logger.debug(f"1111Number of end activity which doesnt have start: {count_inv_paid}")
    #    print(df_result_no_start)
        

    #    df_result_no_end = df_start[~df_start['@@index'].isin(df_end['@@index'])]
    #    unique_no_end = df_result_no_end["project_id"].nunique()
    #    logger.debug(f"Number of events which doesnt have an end but starts with OfferCreate: {unique_no_end}")
    #    count_inv_paid = df_result_no_end.loc[df_result_no_end["activity"]=="invoice paid", 'project_id'].nunique()
    #    df_result_no_end.to_csv("filtered_log_end.csv", index=False)
    #    logger.debug(f"2222Number of end activity which doesnt have start: {count_inv_paid}")


        #df_result_have_end = event_log[~event_log['@@index'].isin(df_end['@@index'])]
    #    unique_have_end = df_end["project_id"].nunique()
        #count_inv_paid = (df_end["activity"] == "invoice paid").sum()
    #    count_inv_paid = df_end.loc[df_end["activity"]=="invoice paid", 'project_id'].nunique()
    #    logger.debug(f"XXXXNumber of events which does have end but no OfferCreate: {count_inv_paid}")

    #    print(df_result_no_start.loc[df_result_no_start["activity"]=="invoice paid", ('project_id','activity')])
        

    #    # Save the filtered log to a CSV file
    #    df_end.to_csv("filtered_log_before_mining.csv", index=False)
    #    logger.info("Filtered log saved to 'filtered_log_before_mining.csv'.")
    #    
    #    unique_all = event_log["project_id"].nunique()
    #    logger.info(f"Number of unique project_id (processes) in the filtered log ALL: {unique_all}")
    #    # Count unique project_id in the filtered log
    #    unique_project_ids_start = df_start["project_id"].nunique()
    #    logger.info(f"Number of unique project_id (processes) in the filtered log START: {unique_project_ids_start}")

    #    unique_project_ids = df_end["project_id"].nunique()
    #    logger.info(f"Number of unique project_id (processes) in the filtered log END: {unique_project_ids}")

        log = log_converter.apply(df_end)

        #heu_net = heuristics_miner.apply_heu(
        #    log,  # your event log
        #    parameters={
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.0,  # Include all dependencies
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.AND_THRESH: 0.0,        # Include all AND relations
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.LOOP_THRESH: 0.0,        # Include all loops
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.MIN_ACT_COUNT: 1,        # Minimum activity count = 1 (no filtering)
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.MIN_DFG_OCCURRENCES: 1,  # Keep all edges in DFG
        #        heuristics_miner.Variants.CLASSIC.value.Parameters.DFG_PRE_CLEANING_NOISE_THRESH: 0.0,  # Disable DFG cleaning
        #    }
        #)

        # Resolve the dependency threshold: explicit request value wins, else
        # the perspective's configured value, else 0.5. Drives the "hide weak
        # connections" slider on the interactive SVG.
        dep_thresh = 0.5
        if request.dependency_threshold is not None:
            dep_thresh = max(0.0, min(1.0, float(request.dependency_threshold)))
        else:
            try:
                from app.pm import pm_handcrafted as _pm_handcrafted
                _cfg = _pm_handcrafted.get_pm_config(request.perspective_id) if request.perspective_id else None
                if _cfg and _cfg.get("dependency_threshold") is not None:
                    dep_thresh = float(_cfg["dependency_threshold"])
            except Exception:
                pass

        # Discover process model using Heuristics Miner
        heu_net = heuristics_miner.apply_heu(log, parameters={
            heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: dep_thresh
        })

        perf_df = calculate_performance_metrics(log)

        bottleneck_dict = find_bottlenecks(perf_df["waiting_time_df"])
        # Make the bottleneck dictionary a dataframe with the keys as headers
        bt_df = pd.DataFrame(bottleneck_dict)
        bt_df.to_csv("waiting_time_activity.csv", index=False)

        # Compute Abschlussquote: share of cases that follow the happy path
        # (Normalablauf or Abkürzung) for the requested perspective.
        try:
            from app.analytics.business_context import happy_path_for
            from app.analytics.prompt_template import _classify_variant as _clf
            _happy = happy_path_for(request.perspective_id) if request.perspective_id else []
            if _happy:
                _classes = [
                    _clf([ev["concept:name"] for ev in case], _happy)
                    for case in log
                ]
                _total = len(_classes)
                _complete = sum(1 for c in _classes if c in ("Normalablauf", "Abkürzung"))
                _completion_rate = round(100.0 * _complete / _total) if _total else None
            else:
                _completion_rate = None
        except Exception:
            _completion_rate = None

        insights = {
            "bottlenecks": find_bottlenecks(perf_df["waiting_time_df"]),
            "connections": analyze_connections(heu_net),
            "loops": find_loops(heu_net),
            "completion_rate": _completion_rate,
            # set the perf_df in performance_metrics with all the keys and values except for 'waiting_time_df'
            "performance_metrics": {
                key: value for key, value in perf_df.items() if key != "waiting_time_df"
            }
        }

        ####################################### HNET Analytics ######################################################

    #    heuristics_summary = """
    #    Aktivitäten: ['angebot erstellen', 'projekt anlegen', 'in arbeit', 'rechnung erstellen', 'rechnung bezahlt']
    #    Abhängigkeiten:
    #    - 'angebot erstellen' -> 'projekt anlegen' (confidence: 0.89)
    #    - 'projekt anlegen' -> 'in arbeit' (confidence: 0.92)
    #    - 'in arbeit' -> 'rechnung erstellen' (confidence: 0.87)
    #    - 'rechnung erstellen' -> 'rechnung bezahlt' (confidence: 0.75)
    #    Schleifen: Keine
    #    Parallelität: Keine
    #    Bottlenecks: 'rechnung erstellen' hat im Durchschnitt eine höhere Dauer
    #    """
    #    activities = heu_net.activities
    #    dependencies = heu_net.dependency_matrix
        #input_conns = heu_net.input_connections
        #output_conns = heu_net.output_connections

     ##   pprint.pprint(vars(heu_net))

        # Extract loops
        #l1_loops = classic.get_loop_two(heu_net)
        #l2_loops = classic.get_loop_three(heu_net)

    #    print("Activity Frequencies:", activities)
    #    print("Dependencies:", dependencies)
        #print("Input Connections:", input_conns)
        #print("Output Connections:", output_conns)
        #print("L1 Loops:", l1_loops)
        #print("L2 Loops:", l2_loops)

        # Prompt to the LLM
    #   prompt = f"""
    #   Analysiere folgendes Prozessmodell und gib verständliche Erkenntnisse für einen Geschäftsinhaber:
    #   
    #   {heuristics_summary}
    #   
    #   Erkläre in einfachen Worten, wie gut die Aktivitäten zusammenarbeiten, ob es Engpässe gibt und wie der Prozess verbessert werden kann.
    #   """
        
        # Create a prompt summarizing the process insights
        #prompt = f"""
        #write a poem about the process mining insights from the Heuristics Net.
        #"""
        
    #    print("Prompt for LLM ----------------------:", prompt)

        # Generate output
        #response = generator(prompt, max_new_tokens=300, do_sample=True, temperature=0.7)[0]['generated_text']
        
        #print("LLM Insight:-----------------\n", response)
        #llm_response = llm(prompt, max_new_tokens=300)[0]['generated_text']
        #print("LLM Response GENERATEDDDD ------------:", llm_response)
        #############################################################################################
        # Wiederholungen (Loops):
        # {l1_loops}
        #############################################################################################

        


        dfg_raw = dfg_discovery.apply(log)

        # Get filtered DFG from Heuristics Net
        #dfg_filtered = heu_net.dfg
        #print("Heuristics Net DFG:", heu_net.dfg)
        #print("Heuristics Net Nodes:", heu_net.nodes)
        
        hnet_node = heu_net.nodes     

        transitions = []
        for node in heu_net.nodes:
            input_string = hnet_node[node]
            pattern = r'{([^}]*)}'
            match = re.search(pattern, str(input_string))
            keys = []
            if match:
                content = match.group(1)
                if content.strip():
                    pairs = content.split(', ')
                    keys = [pair.split(':')[0].strip() for pair in pairs if ':' in pair]
            for target_node in keys:
                if target_node:
                    transitions.append((node, target_node))

        print("Complete Transitions Node.--------", set(transitions))  
        #print("Complete Transitions DFG.--------", set(dfg_filtered.keys()))

        # Find transitions removed by the Heuristics Miner
        filtered_transitions = set(dfg_raw.keys()) - set(transitions)
        #print("DFG RAW------", dfg_raw.keys())
        #print("HNET graph------", set(dfg_filtered.keys()))
        #print("AAAAAFILTERED--------", filtered_transitions)
        
        # Collect case IDs, timestamps, and activities for filtered transitions
        filtered_data = []
        cnt = 0
        #print("VVVVVVVVVVVVV", len(log))
        for trace in log:  # Iterate through PM4Py EventLog
            case_id = trace.attributes.get("concept:name")  # Match your case ID column
            #print("Case ID", case_id)
            cnt += 1
            for i in range(len(trace) - 1):
                current_event = trace[i]
                next_event = trace[i + 1]
                current_act = current_event["concept:name"]  # Use "concept:name" for activity
                next_act = next_event["concept:name"]
                transition = (current_act, next_act)
                #print("CCCCCCCCCCC", current_event)
                if transition in filtered_transitions:
                    current_act = current_act.replace(' ', '_')
                    next_act = next_act.replace(' ', '_')
                    filtered_data.append({
                        "project_id": case_id,
                        "timestamp": current_event["time:timestamp"].strftime("%Y-%m-%d"),
                        "transition": f"{current_act} → {next_act}"
                    })

        print(f"Number of processes: {cnt}")
        # Save filtered transitions to CSV (in temp directory)
        #print("SSSSS", filtered_data)
        #with tempfile.NamedTemporaryFile(delete=False, suffix=".csv", mode="w") as tmp_csv:
        #    writer = csv.DictWriter(tmp_csv, fieldnames=["case_id", "timestamp", "from_activity", "to_activity", "transition"])
        #    writer.writeheader()
        #    writer.writerows(filtered_data)
        #    csv_path = tmp_csv.name
        #    logger.info(f"Filtered transitions saved to {csv_path}")

        # Define the CSV file path
        csv_path = 'filtered_transitions.csv'

        # Define the header
        header = ["project_id", "timestamp", "transition"]
        
        # Write data to CSV file
        # The visualization sums will include frequencies from both retained and filtered transitions
        with open(csv_path, mode='w', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=header)
            writer.writeheader()
            writer.writerows(filtered_data)
        
        print(f"Filtered transitions saved to {csv_path}")

        # Generate visualization
        # Heuristics Net
        if request.vis_type == "hnet":
            # Interactive SVG path: emit a graphviz SVG with decodable element
            # ids + a sidecar metadata map so the frontend can wire
            # click-to-drilldown and a dependency-threshold slider. PNG/JPG
            # keep the legacy pm4py raster path for back-compat.
            if request.output_format == "svg" and not single_case:
                from app.pm import hnet_render
                try:
                    svg, graph_meta = hnet_render.render_svg(
                        heu_net,
                        dependency_threshold=dep_thresh,
                        # Pass the full {activity: count} maps so the green/orange
                        # start/end connectors can show their frequencies.
                        start_activities=start_activities,
                        end_activities=end_activities,
                    )
                except Exception as _svg_err:
                    logger.error(f"Interactive SVG render failed: {_svg_err}")
                    raise HTTPException(status_code=500, detail=f"SVG render failed: {_svg_err}") from _svg_err
                return JSONResponse(content={
                    "svg": svg,
                    "graph_meta": graph_meta,
                    "analytics": insights,
                    "case_events": case_events,
                    "single_case": single_case,
                    "dependency_threshold": dep_thresh,
                })

            gviz = hn_visualizer.apply(heu_net)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{request.output_format}") as temp_file:
                hn_visualizer.save(gviz, temp_file.name)
                temp_main = temp_file.name

            # Collect additional images
            image_paths = [temp_main] + glob.glob("imgs/output_*.png")  # e.g. temp/extra_1.png, temp/extra_2.png

            # Read image and encode to base64
            images_base64 = []
            for path in image_paths:
                with open(path, "rb") as img_file:
                    images_base64.append(base64.b64encode(img_file.read()).decode("utf-8"))

            analytics = insights
            # Return both image and analytics
            return JSONResponse(content={
                "images": images_base64,
                "analytics": analytics,
                "case_events": case_events,
                "single_case": single_case,
            })
                #return FileResponse(temp_file.name, media_type=f"image/{request.output_format}", filename=f"hn_model.{request.output_format}")

        # DFG
        if request.vis_type == "dfg":            
            dfg = dfg_discovery.apply(log)
            if request.start_activity and request.start_activity.lower() != "all" and request.end_activity and request.end_activity.lower() != "all":
                print("START ACT DFGGG -**************************")
                gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY, parameters={
                    "start_activities": {request.start_activity.lower(): start_activities[request.start_activity.lower()]},  #start_activities, #{'offer create': start_activities['offer create']},  # Specify start activities
                    "end_activities": {request.end_activity.lower(): end_activities[request.end_activity.lower()]}   # Specify end activities
                })
            elif request.start_activity and request.start_activity.lower() != "all":
                print("START ACT 2ndd DFGGG -**************************")
                gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY, parameters={
                    "start_activities": {request.start_activity.lower(): start_activities[request.start_activity.lower()]}  #start_activities, #{'offer create': start_activities['offer create']},  # Specify start activities
                })
            elif request.end_activity and request.end_activity.lower() != "all":
                print("START ACT 3rddd DFGGG -**************************")
                gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY, parameters={  #start_activities, #{'offer create': start_activities['offer create']},  # Specify start activities
                    "end_activities": {request.end_activity.lower(): end_activities[request.end_activity.lower()]}   # Specify end activities
                })
            else:
                gviz = dfg_visualization.apply(dfg, log=log, variant=dfg_visualization.Variants.FREQUENCY, parameters={})            
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{request.output_format}") as temp_file:
                dfg_visualization.save(gviz, temp_file.name)
                temp_main = temp_file.name

            # Collect additional images
            image_paths = [temp_main] + glob.glob("imgs/output_*.png")  # e.g. temp/extra_1.png, temp/extra_2.png

            # Read image and encode to base64
            images_base64 = []
            for path in image_paths:
                with open(path, "rb") as img_file:
                    images_base64.append(base64.b64encode(img_file.read()).decode("utf-8"))
                
            analytics = insights
            # Return both image and analytics
            return JSONResponse(content={
                "images": images_base64,
                "analytics": analytics,
                "case_events": case_events,
                "single_case": single_case,
            })
            #return FileResponse(temp_file.name, media_type=f"image/{request.output_format}", filename=f"dfg_model.{request.output_format}")

        # BPMN
        if request.vis_type == "bpmn": 
            graph_path = f"temp/bpmn_graph.{request.output_format}"
            bpmn_model = pm.discover_bpmn_inductive(log)
            gviz = bpmn_visualizer.apply(bpmn_model)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{request.output_format}") as temp_file:
                bpmn_visualizer.save(gviz, temp_file.name)
                temp_main = temp_file.name
            
            # Collect additional images
            image_paths = [temp_main] + glob.glob("imgs/output_*.png")  # e.g. temp/extra_1.png, temp/extra_2.png

            # Read image and encode to base64
            images_base64 = []
            for path in image_paths:
                with open(path, "rb") as img_file:
                    images_base64.append(base64.b64encode(img_file.read()).decode("utf-8"))
                
            analytics = insights
            # Return both image and analytics
            return JSONResponse(content={
                "images": images_base64,
                "analytics": analytics,
                "case_events": case_events,
                "single_case": single_case,
            })
            #return FileResponse(temp_file.name, media_type=f"image/request.{request.output_format}", filename=f"bpmn_model.{request.output_format}")
        
        # Process Tree
        if request.vis_type == "pt": 
            graph_path = f"temp/pt_graph.{request.output_format}"
            process_tree = pm.discover_process_tree_inductive(log)
            gviz = pt_visualizer.apply(process_tree)
            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{request.output_format}") as temp_file:
                pt_visualizer.save(gviz, temp_file.name)
                temp_main = temp_file.name

            # Collect additional images
            image_paths = [temp_main] + glob.glob("imgs/output_*.png")  # e.g. temp/extra_1.png, temp/extra_2.png

            # Read image and encode to base64
            images_base64 = []
            for path in image_paths:
                with open(path, "rb") as img_file:
                    images_base64.append(base64.b64encode(img_file.read()).decode("utf-8"))
                
            analytics = insights
            # Return both image and analytics
            return JSONResponse(content={
                "images": images_base64,
                "analytics": analytics,
                "case_events": case_events,
                "single_case": single_case,
            })
            #return FileResponse(temp_file.name, media_type=f"image/{request.output_format}", filename=f"pt_model.{request.output_format}")       

   

        logger.info(f"Process graph generated at {graph_path}")
        return FileResponse(graph_path, media_type=f"image/{request.output_format}", filename=os.path.basename(graph_path))
    
    except Exception as e:
        logger.error(f"An error occurred: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e

def process_invoice_csv(file_path: str) -> pd.DataFrame:
    """Processes the invoice CSV file and returns a DataFrame."""
    invoice = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_inv = pd.DataFrame()
    df_inv['project_id']=invoice['project_id']
    df_inv['activity']='rechnung erstellen'
    invoice['invoice_date']=pd.to_datetime(invoice['invoice_date'])  
    invoice['invoice_date'] = invoice['invoice_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))    
    df_inv['timestamp'] = invoice['invoice_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_inv

def process_paid_csv(file_path: str, invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the Paid CSV file and returns a DataFrame."""
    paid = pd.read_csv(file_path, sep=';')     #, encoding='latin-1'
    # Merge the tables on 'invoice_id'
    paid = pd.merge(paid, invoice[['invoice_id', 'project_id']], on='invoice_id', how='left')
    df_paid = pd.DataFrame()
    
    df_paid['project_id']=paid['project_id']
    df_paid['activity'] = 'rechnung bezahlt'
    paid['paid_date']=pd.to_datetime(paid['paid_date'], errors='coerce')
    last_valid_date = None
    for i in range(len(paid)):
        if pd.isna(paid.loc[i, 'paid_date']):  # If the date is NaT (invalid or blank)
            if last_valid_date is not None:
                # Add one day to the last valid date
                paid.loc[i, 'paid_date'] = last_valid_date + pd.Timedelta(days=1)
            last_valid_date = paid.loc[i, 'paid_date']  # Update the last valid date
        else:
            # If date is valid, update the last_valid_date to current date
            last_valid_date = paid.loc[i, 'paid_date']    
    paid['paid_date'] = paid['paid_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))    
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_paid['timestamp'] = paid['paid_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_paid


def process_offer_csv(file_path: str) -> pd.DataFrame:
    """Processes the Offer CSV file and returns a DataFrame."""
    # read in all our data
    offer = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_offer = pd.DataFrame()
    df_offer['project_id']=offer['project_id']
    df_offer['activity']='angebot erstellen'
    # Data Cleaning
    offer.loc[offer['offer_date']=='0022-10-13', 'offer_date'] = '2023-01-13' 
    # Feature Engineering
    offer['offer_date']=pd.to_datetime(offer['offer_date'], errors='coerce')
    offer['offer_date'] = offer['offer_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    df_offer['timestamp'] = offer['offer_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_offer

def process_project_csv(file_path: str) -> pd.DataFrame:
    """Processes the project CSV file and returns a DataFrame."""
    project = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_project = pd.DataFrame()
    df_project['project_id']=project['project_id']
    df_project['activity']='projekt anlegen'
    # Feature Engineering
    project['project_date']=pd.to_datetime(project['project_date'])
    project['project_date'] = project['project_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_project


def process_work_csv(file_path: str) -> pd.DataFrame:
    """Processes the Work CSV file and returns a DataFrame."""
    # read in all our data
    work = pd.read_csv(file_path, sep=';')     #, encoding='latin-1'
    df_work = pd.DataFrame()
    df_work['project_id']=work['projectid']
    df_work['activity']='in arbeit'    
    # Feature Engineering
    work['datum']=pd.to_datetime(work['datum'])
    work['datum'] = work['datum'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_work['timestamp'] = work['datum'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work

def process_invoice_db(invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the invoice table and returns a DataFrame."""
    df_inv = pd.DataFrame()
    df_inv['project_id'] = invoice['project_id']
    df_inv['activity'] = 'rechnung erstellen'
    invoice['invoice_date'] = pd.to_datetime(invoice['invoice_date'])
    invoice['invoice_date'] = invoice['invoice_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_inv['timestamp'] = invoice['invoice_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_inv


def process_paid_db(paid: pd.DataFrame, invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the paid table and returns a DataFrame."""
    paid = pd.merge(paid, invoice[['invoice_id', 'project_id']], on='invoice_id', how='left')
    df_paid = pd.DataFrame()
    df_paid['project_id'] = paid['project_id']
    df_paid['activity'] = 'rechnung bezahlt'
    paid['paid_date'] = pd.to_datetime(paid['paid_date'], errors='coerce')
    last_valid_date = None
    for i in range(len(paid)):
        if pd.isna(paid.loc[i, 'paid_date']):  # If the date is NaT (invalid or blank)
            if last_valid_date is not None:
                # Add one day to the last valid date
                paid.loc[i, 'paid_date'] = last_valid_date + pd.Timedelta(days=1)
            last_valid_date = paid.loc[i, 'paid_date']  # Update the last valid date
        else:
            # If date is valid, update the last_valid_date to current date
            last_valid_date = paid.loc[i, 'paid_date'] 
    paid['paid_date'] = paid['paid_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_paid['timestamp'] = paid['paid_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_paid


def process_offer_db(offer: pd.DataFrame) -> pd.DataFrame:
    """Processes the offer table and returns a DataFrame."""
    df_offer = pd.DataFrame()
    df_offer['project_id'] = offer['project_id']
    df_offer['activity'] = 'angebot erstellen'
    # Data Cleaning
    offer.loc[offer['offer_date']=='0022-10-13', 'offer_date'] = '2023-01-13'
    offer['offer_date'] = pd.to_datetime(offer['offer_date'], errors='coerce')
    offer['offer_date'] = offer['offer_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_offer['timestamp'] = offer['offer_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_offer


def process_project_db(project: pd.DataFrame) -> pd.DataFrame:
    """Processes the project table and returns a DataFrame."""
    df_project = pd.DataFrame()
    df_project['project_id'] = project['project_id']
    df_project['activity'] = 'projekt anlegen'
    project['project_date'] = pd.to_datetime(project['project_date'])
    project['project_date'] = project['project_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_project


def process_work_db(work: pd.DataFrame) -> pd.DataFrame:
    """Processes the work table and returns a DataFrame."""
    df_work = pd.DataFrame()
    df_work['project_id'] = work['projectid']
    df_work['activity'] = 'in arbeit'
    work['datum'] = pd.to_datetime(work['datum'])
    work['datum'] = work['datum'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_work['timestamp'] = work['datum'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work

def calculate_performance_metrics(log):
    """Calculate performance metrics compatible with PM4Py 2.7"""

    # Get activity durations (fixed approach)
    #transition_gaps = {}
    #pid_dict = {}
    case_duration_dict = {}
    activities = pm.get_event_attribute_values(log, 'concept:name')
    #cnt = 0

    print("ACT freq_",activities)
    avg_waiting_after_activity = defaultdict(list)

    rows = []

    # New timestamp-based duration calculation
    for case in log:
        if len(case) == 0:
            continue
        case_id = case[0].get('project_id') or case.attributes.get('concept:name', 'unknown')
        casedur = (case[len(case) - 1]['time:timestamp'] - case[0]['time:timestamp']).total_seconds() / 86400
        case_duration_dict[str(case_id)] = casedur
        for i in range(len(case) - 1):
            src = case[i]['concept:name']
            tgt = case[i+1]['concept:name']
            gap = (case[i+1]['time:timestamp'] - case[i]['time:timestamp']).total_seconds() / 86400
    
            # Store as: (src, tgt) -> list of {case_id, gap}
            #transition_gaps.setdefault((src, tgt), []).append({
            #    "case_id": case_id,
            #    "waiting_time_days": gap
            #})

            rows.append({
                "case_id": case_id,
                "src": src,
                "tgt": tgt,
                "waiting_time_days": gap
            })

            avg_waiting_after_activity[src].append(gap)



            ##current_act = case[i]['concept:name']
            ###current_pid = case[i]['project_id']
            ##next_time = case[i+1]['time:timestamp']
            ##current_time = case[i]['time:timestamp']
            ##duration = (next_time - current_time).total_seconds() / 86400  # 3600 hours
            ##
            ##if current_act not in activity_durations:
            ##    activity_durations[current_act] = []
            ##activity_durations[current_act].append(duration)

            #if current_act not in pid_dict:
            #    pid_dict[current_act] = []
            #pid_dict[current_act].append(current_pid)
    #srt_dur = dict(sorted(case_duration_dict.items(), key=lambda item: item[1]))
    #print("Case DURATIONS DETAIL_________", srt_dur)
    #print("Case CNTTTTTT_________", cnt)
    
    # Calculate averages
    #avg_activity_durations = {
    #    act: statistics.mean(durs) if durs else 0
    #    for act, durs in activity_durations.items()
    #}
    #print("AVG ACT Durations  ------", avg_activity_durations)

    df = pd.DataFrame(rows)
    # Save this dataframe to a csv file so that I can load it later for chromadb and other analytics
    #df.to_csv("waiting_time_df.csv", index=False)
    #print(df)

    # Compute averages
    #avg_waiting_after_activity = {
    #    act: sum(times)/len(times) for act, times in avg_waiting_after_activity.items()
    #}
    avg_waiting_after_activity = (
    df.groupby("src")["waiting_time_days"]
      .mean()
      .to_dict()
)
    
    avg_duration = statistics.mean(case_duration_dict.values()) if case_duration_dict.values() else 0   # in seconds
    #avg_duration /= 3600
    print("AVG CASE DURATION   ------", avg_duration)
    #print("Transition Gaps:", transition_gaps)
    return {
        "average_case_duration": avg_duration,              # hours
        "waiting_times": avg_waiting_after_activity,       # hours
        "activity_frequencies": {k: v for k, v in activities.items()},
        "total_cases": len(log),
        "waiting_time_df": df
    }

def find_bottlenecks_dyna(
    df: pd.DataFrame, 
    thresholds: dict = None, 
    global_threshold: float = 3.0, 
    mode: str = "static",   # "static" or "dynamic"
    std_factor: float = 1.0 # multiplier for std in dynamic mode
):             # Dynamic way to set the threshold
    """
    Find bottlenecked cases per activity.

    Args:
        df: DataFrame with columns [case_id, src, tgt, waiting_time_days]
        thresholds: dict of {activity: threshold_days}, optional (for static mode)
        global_threshold: default threshold if activity not in thresholds (static mode)
        mode: "static" or "dynamic"
        std_factor: threshold = mean + std_factor * std (dynamic mode)

    Returns:
        List[dict] with bottleneck details
    """
    results = []

    # Precompute thresholds per activity if dynamic
    activity_thresholds = {}
    if mode == "dynamic":
        stats = df.groupby("src")["waiting_time_days"].agg(["mean", "std"]).fillna(0)
        for activity, row in stats.iterrows():
            activity_thresholds[activity] = row["mean"] + std_factor * row["std"]

    for _, row in df.iterrows():
        activity = row["src"]
        case_id = row["case_id"]
        waiting = row["waiting_time_days"]

        # Determine threshold
        if mode == "dynamic":
            th = activity_thresholds.get(activity, global_threshold)
        else:  # static
            th = thresholds.get(activity, global_threshold) if thresholds else global_threshold

        # Check bottleneck
        if waiting >= th:
            results.append({
                "case_id": case_id,
                "activity": activity,
                "waiting_days": round(waiting, 2),
                "threshold": round(th, 2),
                "tgt": row["tgt"],
                "impact_factor": round(waiting, 2)  # could refine
            })

    return results

def find_bottlenecks(df: pd.DataFrame, thresholds: dict = None, global_threshold: float = 100.0): # Logic for Project specific Bottlenecks
    """
    Find bottlenecked cases per activity.
    
    Args:
        df: DataFrame with columns [case_id, src, tgt, waiting_time_days]
        thresholds: dict of {activity: threshold_days}, optional
        global_threshold: default threshold if activity not in thresholds
    
    Returns:
        List[dict] with bottleneck details
    """
    results = []

    for _, row in df.iterrows():
        activity = row["src"]
        case_id = row["case_id"]
        waiting = row["waiting_time_days"]

        # pick threshold
        th = thresholds.get(activity, global_threshold) if thresholds else global_threshold

        if waiting >= th:
            results.append({
                "case_id": case_id,
                "activity": activity,
                "waiting_days": round(waiting, 2),
                "tgt": row["tgt"],   # useful for context
                "impact_factor": round(waiting, 2),  # could refine (waiting * frequency, etc.)
            })
    
    return results

def find_bottlenecks_3(df: pd.DataFrame, threshold: float = 3.0): # Logic for overall Activity Bottlenecks
    """
    Finds bottleneck activities based on waiting time threshold.
    
    Args:
        df: Flattened waiting-time DataFrame
        threshold: min average waiting time in days for bottleneck
    
    Returns:
        List[dict] with bottleneck activity details
    """
    results = []

    grouped = (
        df.groupby("src")["waiting_time_days"]
          .agg(["mean", "count", "max"])
          .reset_index()
    )

    for _, row in grouped.iterrows():
        if row["mean"] >= threshold:  # mark as bottleneck
            results.append({
                "activity": row["src"],
                "avg_waiting_days": round(row["mean"], 2),
                "frequency": int(row["count"]),
                "max_waiting_days": round(row["max"], 2),
                "impact_factor": round(row["mean"] * row["count"], 2)  # simple proxy
            })
    
    return results

def find_bottlenecks_x(df: pd.DataFrame) -> List[Dict]: # Old Logic
    """Identify bottlenecks using modern PM4Py"""
    bottlenecks = []
    avg_duration = df["average_case_duration"]
    waiting_times = df["waiting_times"]
    
    if avg_duration <= 0:
        return []
    
    # Find activities with duration > 1.5x average
    for activity, waiting in waiting_times.items():
        if waiting > avg_duration * 1.5:
            impact = waiting / avg_duration
            bottlenecks.append({
                "activity": activity,
                "duration_hours": round(waiting, 2),
                "impact_factor": round(impact, 1),
                "frequency": df["activity_frequencies"].get(activity, 0)
            })
    
    return sorted(bottlenecks, key=lambda x: x["duration_hours"], reverse=True)[:3]

def analyze_connections(heu_net) -> Dict:
    """Analyze strong and weak connections in PM4Py 2.7"""
    connections = {
        "strong": [],
        "medium": [],
        "weak": [],
    }
    pattern = r'{([^}]*)}'
    for source_node in heu_net.nodes:
        node_str = str(heu_net.nodes[source_node])
        # Locate the connections block — the exact substring depends on the
        # pm4py version and node type, so guard defensively.
        parts = node_str.split("connections:")
        if len(parts) < 2:
            continue
        connections_str = parts[1].strip("{}() ")
        for connection in connections_str.split(", "):
            if not connection or ":[" not in connection:
                continue
            try:
                target_node, values = connection.split(":[", 1)
                target_node = target_node.strip()
                strength = float(values.split("]")[0])
            except (ValueError, IndexError):
                continue
            conn_data = {
                "from": source_node,
                "to": target_node,
                "strength": round(strength, 4),
                "label": f"{source_node} → {target_node}",
            }
            if strength >= 0.7:
                connections["strong"].append(conn_data)
            elif strength <= 0.3:
                connections["weak"].append(conn_data)
            else:
                connections["medium"].append(conn_data)
    for category in connections.values():
        category.sort(key=lambda x: x["strength"], reverse=True)
    return connections

def find_loops(heu_net) -> List[Dict]:
    """Identify self-loops in PM4Py 2.7 heuristics net."""
    loops = []
    pattern = r'{([^}]*)}'
    for node in heu_net.nodes:
        node_str = str(heu_net.nodes[node])
        match = re.search(pattern, node_str)
        if not match:
            continue
        content = match.group(1)
        if not content.strip():
            continue
        pairs = [p for p in content.split(', ') if ':' in p]
        keys = [p.split(':')[0].strip() for p in pairs]
        vals = [p.split(':', 1)[1].strip() for p in pairs]
        mdict = dict(zip(keys, vals))
        if node in mdict:
            try:
                strength = float(mdict[node].strip("[]"))
            except (ValueError, AttributeError):
                continue
            if strength > 0.2:
                loops.append({
                    "activity": node,
                    "strength": round(strength, 4),
                    "label": f"Repeats {round(strength * 100)}%",
                })
    return sorted(loops, key=lambda x: x["strength"], reverse=True)

def format_prompt(query_text: str, results):
    context_text = "\n\n---\n\n".join([doc.page_content for doc, _score in results])
    prompt_template = ChatPromptTemplate.from_template(PROMPT_TEMPLATE)
    return prompt_template.format(context=context_text, question=query_text)


