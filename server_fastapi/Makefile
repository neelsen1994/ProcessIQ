.PHONY: eval eval-sql eval-agent fixture

# CI gate — dependency-free, no LLM required.
eval-sql:
	python3 eval/run_eval.py --mode sql

# Real NL->SQL execution accuracy — requires `ollama serve` reachable at $OLLAMA_HOST.
eval-agent:
	python3 eval/run_eval.py --mode agent

eval:
	python3 eval/run_eval.py --mode all

fixture:
	python3 eval/generate_fixture.py
