###################################################################################################
# Thisscript is just for testing if the LLM
# can be queried correctly. It sends a simple prompt to the specified model and prints the response.
###################################################################################################
import requests
import json

# --- CONFIG ---
OLLAMA_HOST = "http://141.79.232.130:1143"
MODEL = "gpt-oss:20b"
PROMPT = "Explain what a VPN is in simple terms."

# --- REQUEST ---
url = f"{OLLAMA_HOST}/api/generate"

payload = {
    "model": MODEL,
    "prompt": PROMPT,
    "stream": True
}


with requests.post(url, json=payload, stream=True) as r:
    for line in r.iter_lines():
        if line:
            data = json.loads(line)
            print(data.get("response", ""), end="", flush=True)
