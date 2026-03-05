from transformers import AutoTokenizer, AutoModelForSeq2SeqLM, pipeline

model_id = "google/flan-t5-large"  # or flan-t5-base

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForSeq2SeqLM.from_pretrained(model_id)

llm = pipeline("text2text-generation", model=model, tokenizer=tokenizer)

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
What is the name of the president of america.
"""

# Create a prompt summarizing the process insights
#prompt = f"""
#write a poem about the process mining insights from the Heuristics Net.
#"""

print("Prompt for LLM ----------------------:", prompt)
# Generate output
response = llm(prompt, max_new_tokens=300, do_sample=True, temperature=0.7)[0]['generated_text']
print("LLM Insight:-----------------\n", response)