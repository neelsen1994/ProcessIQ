import requests
import json

def generate_llm_insight(prompt: str, model: str = "mistral:latest") -> str:      #llama2:7b-chat
    print("Prompt start ----------------------:")
    try:
        response = requests.post("http://localhost:1143/api/generate", json={
            "model": model,
            "prompt": prompt,
            "stream": False
        })
        #result = response.json()
        print("fsdfsdfsf", response)
        if response.status_code == 200:
            return f"Yayyy: {response.status_code} - {response.text}" 
    except Exception as e:
        return f"LLM generation failed: {e}"

if __name__ == "__main__":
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

    Erkläre auf Deutsch in einfachen Worten, wie gut die Aktivitäten zusammenarbeiten, ob es Engpässe gibt und wie der Prozess verbessert werden kann.
    """
        
    insight = generate_llm_insight(prompt)
    print("LLM Insight:", insight)