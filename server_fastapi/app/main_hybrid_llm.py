import pandas as pd
import ollama
import re
import traceback
from langchain_chroma import Chroma
from rag.get_embedding_function import get_embedding_function
from chromadb import PersistentClient
import json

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
        df_inv = pd.read_csv(file_path, sep=';') #process_invoice_csv(file_path)
        #invoice = pd.read_csv(file_path, sep=';')
    elif file == "modul_invoice_paid_important.csv":
        df_paid = pd.read_csv(file_path, sep=';') #process_paid_csv(file_path, invoice)
    elif file == "modul_project_important.csv":
        df_project = pd.read_csv(file_path, sep=';') #process_project_csv(file_path)                
    elif file == "modul_offer_important.csv":
        df_offer = pd.read_csv(file_path, sep=';') #process_offer_csv(file_path)  
    elif file == "modul_kostenkontrolle_buchungen_important.csv":
        df_work = pd.read_csv(file_path, sep=';') #process_work_csv(file_path)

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
        "df_inv": df_inv.copy(),
        "df_projects": df_project.copy(),
        "df_work": df_work.copy(),
        "df_paid": df_paid.copy(),
        "df_offer": df_offer.copy(),
        "pd": pd
    }

    exec(code, {}, env)
    return env.get("result", None)

#schema_text = (
#    "You have access to the following pandas DataFrames:\n\n" +
#    describe_df("df_inv", df_inv) +
#    describe_df("df_paid", df_paid) +
#    describe_df("df_project", df_project) +
#    describe_df("df_offer", df_offer) +
#    describe_df("df_work", df_work) +
#    "\nUse ONLY these DataFrames. Do NOT invent columns.\n"
#)

schema_text = json.dumps({
    "df_inv": list(df_inv.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_paid": list(df_paid.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_project": list(df_project.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_offer": list(df_offer.dtypes.apply(lambda x: str(x)).to_dict().items()),
    "df_work": list(df_work.dtypes.apply(lambda x: str(x)).to_dict().items())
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

#SYSTEM_PROMPT = (
#    "You are a data analyst in process mining. You generate pandas code to answer user questions or answer questions based on the retrived document.\n"
#    "If the answer can be fully answered from the provided RAG documents, return ONLY natural language text and no code. \n"
#    "If answering requires computation on the DataFrames, return ONLY Python code and NO natural language.\n"
#    "When producing code, ALWAYS enclose the code inside triple-backtick fenced code blocks like:\n"
#    "```python\n"
#    " # code here\n"
#    "```\n"
#    " - Do not output any code outside fenced code blocks. Never mix plain text with code in the same block.\n\n"
#    "Never mix Python and text in the same response.\n"
#    + schema_text +
#    few_shots
#)

CHROMA_PATH = "chroma"   #"../../chroma"
DATA_PATH = "../../data_de"      #"../../data"

COLLECTION_NAME = "Bottlenecks"   #"Bottlenecks"

embedding_function = get_embedding_function("huggingface") #OpenAIEmbeddings() #get_embedding_function()
db = Chroma(collection_name=COLLECTION_NAME, persist_directory=CHROMA_PATH, embedding_function=embedding_function)
###### only to test chroma client directly ###
client = PersistentClient(path="./chroma")
print("All Collections in the DB", client.list_collections())
collection = client.get_collection(COLLECTION_NAME)
print("Collection Metadata", collection.metadata)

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

def llm_explain_result(question, result):
    explanation_prompt = f"""
You are a smart assistant. The user asked:

{question}

The computed result is:

{result}

Write a clear, simple explanation.
"""
    response = ollama.chat(
        model="gpt-oss:20b",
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

#C) **NEVER mix Python code and text in the same response.**
#   It must be 100% text OR 100% code.

# --- Load your tables ---
#df_events = pd.read_csv("events.csv")
#df_projects = pd.read_csv("Project.csv")
#df_employees = pd.read_csv("Employee.csv")
#df_invoices = pd.read_csv("Invoice.csv")
#df_paid = pd.read_csv("Invoice_paid.csv")

# Step 2: Combine processed logs
event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)

# --- Ollama API endpoint ---
OLLAMA_URL = "http://localhost:1143/api/generate" # default Ollama REST API port
MODEL_NAME = "llama2:13b"

def ask_llm(question):
    print("\n=== USER QUESTION ===")
    print(question)

    # Step 1: Retrieve documents from Chroma RAG
    rag_results = db.similarity_search_with_score(query=question, k=3)

    print("System Prompt:", SYSTEM_PROMPT)
    #print("SCHEMA", schema_text)
    print("RAG COntext", rag_results)

    prompt = build_hybrid_prompt(
        user_query=question,
        rag_results=rag_results,
        schema_text=schema_text,
        few_shots=few_shots
    )

    response = ollama.chat(
        model="gpt-oss:120b",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ]
    )

    llm_output = response['message']['content']
    print("\n=== RAW LLM OUTPUT ===")
    print(llm_output)

    # Step 4: Decide if it's code or text
    mode, content = route_llm_output(llm_output)

    if mode == "text":
        # Pure RAG answer → return directly
        print("ONLY TEXT ANSWER DETECTED -------------")
        return {"answer": content}

    if mode == "code":
        print("ONLY CODE ANSWER DETECTED -------------")
        try:
            result = execute_generated_code(content)
            simple_text = format_result_for_user(question, result)
            natural_text = llm_explain_result(question, simple_text)
            return {"answer": natural_text, "raw_result": result}
        except Exception as e:
            return {"error": str(e), "generated_code": content}

    #code = extract_code(llm_output)

    #print("\n=== EXTRACTED PYTHON CODE ===")
    #print(code)
    #exit()

    # Prepare execution environment
    #local_env = {
    #    "df_inv": df_inv.copy(),
    #    "df_projects": df_projects.copy(),
    #    "df_invoices": df_invoices.copy(),
    #    "df_paid": df_paid.copy(),
    #    "pd": pd
    #}

    #try:
    #    exec(code, {}, local_env)
    #    result = local_env.get("result", None)
    #except Exception as e:
    #    traceback.print_exc()
    #    result = f"Error while executing LLM code: {e}"
#
    #print("\n=== FINAL RESULT ===")
    #print(result)
    #return result

if __name__ == "__main__":

    #print(execute_generated_code("result = df_projects.shape[0]"))
    while True:
        q = input("\nAsk a question (or 'exit'): ")
        if q.lower() == "exit":
            break
        res = ask_llm(q)
        print("Query Output:", res)
