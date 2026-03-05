from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
 
model_name = "mistralai/Mistral-7B-Instruct-v0.2"

tokenizer = AutoTokenizer.from_pretrained(model_name)
model = AutoModelForCausalLM.from_pretrained(
    model_name    # Optional: saves VRAM if using bitsandbytes
)

# Create a generation pipeline
generator = pipeline("text-generation", model=model, tokenizer=tokenizer)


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

# Create a prompt summarizing the process insights
#prompt = f"""
#write a poem about the process mining insights from the Heuristics Net.
#"""

print("Prompt for LLM ----------------------:", prompt)
# Generate output
response = generator(prompt, max_new_tokens=300, do_sample=True, temperature=0.7)[0]['generated_text']
print("LLM Insight:-----------------\n", response)