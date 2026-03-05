from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline, BitsAndBytesConfig
import torch

model_id = "mistralai/Mistral-7B-Instruct-v0.2"

bnb_config = BitsAndBytesConfig(
    load_in_4bit=True,
    bnb_4bit_quant_type="nf4",
    bnb_4bit_use_double_quant=True,
    bnb_4bit_compute_dtype=torch.float16,
)

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForCausalLM.from_pretrained(
    model_id,
    quantization_config=bnb_config,
    device_map="auto"
)

llm = pipeline("text-generation", model=model, tokenizer=tokenizer)

heuristics_summary = """
Aktivitäten: ['angebot erstellen', 'projekt anlegen', 'in arbeit', 'rechnung erstellen', 'rechnung bezahlt']
Abhängigkeiten:
- 'angebot erstellen' -> 'projekt anlegen' (confidence: 0.89)
- 'projekt anlegen' -> 'in arbeit' (confidence: 0.92)
- 'in arbeit' -> 'rechnung erstellen' (confidence: 0.87)
- 'rechnung erstellen' -> 'rechnung bezahlt' (confidence: 0.75)
Schleifen: Keine
Parallelität: Keine
Bottlenecks: 'rechnung erstellen' hat im Durchschnitt eine höhere Dauer
"""

prompt = f"""
Analysiere folgendes Prozessmodell und gib verständliche Erkenntnisse für einen Geschäftsinhaber:

{heuristics_summary}

Erkläre in einfachen Worten, wie gut die Aktivitäten zusammenarbeiten, ob es Engpässe gibt und wie der Prozess verbessert werden kann.
"""

response = llm(prompt, max_new_tokens=300)[0]["generated_text"]
print("Insights -------------", response)