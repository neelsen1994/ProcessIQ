import requests
import json

# Your payload for the Ollama model
payload = {
    "model": "mistral:latest",  # Specify the model you want to use
    "prompt": "Explain Process mining to a layman in simple terms.",
 #   "temperature": 0.7,
 #   "max_tokens": 300,
 #   "top_p": 0.9,
 #   "top_k": 50,
 #   "repetition_penalty": 1.2,
 #   "stop": ["\n\n"],
 #   "presence_penalty": 0.5,
 #   "frequency_penalty": 0.5,
 #   "best_of": 1,   
    "stream": True
}

# Start the streamed request
response = requests.post("http://localhost:1143/api/generate", json=payload, stream=True)

# Read each streamed line in real-time
print("AI Response:\n")
for line in response.iter_lines():
    if line:
        try:
            json_data = json.loads(line.decode("utf-8"))
            content = json_data.get("response", "")
            print(content, end="", flush=True)  # Print without newline and flush to show in real-time
        except json.JSONDecodeError:
            continue