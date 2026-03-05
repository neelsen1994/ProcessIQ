# Example API calls

Base URL: `http://localhost:7000`

## Preprocessing pipeline

### 1. Test DB connection
```bash
curl -X POST http://localhost:7000/preprocessing/connect \
  -H "Content-Type: application/json" \
  -d '{"host":"141.79.71.206","port":5433,"db_name":"kotyza","user":"dsen1","password":"DsEn1_dev_KINCHI"}'
```
Expected: `{"success":true,"message":"Connected","server_version":"PostgreSQL 16.11..."}`

---

### 2. Introspect schema (save run_id from response)
```bash
curl -X POST http://localhost:7000/preprocessing/introspect \
  -H "Content-Type: application/json" \
  -d '{}'
```
Expected: `{"run_id":"20260305T...","table_count":119,"tables":[...],"artifact_path":"..."}`

---

### 3. Infer relationships (use run_id from step 2)
```bash
curl -X POST http://localhost:7000/preprocessing/infer-relationships \
  -H "Content-Type: application/json" \
  -d '{"run_id":"20260305T124811Z","validate_data":false}'
```
Expected: `{"run_id":"...","node_count":29,"edge_count":469,"graph":{...}}`

---

### 4. Describe tables via LLM (requires Ollama)
```bash
curl -X POST http://localhost:7000/preprocessing/describe-tables \
  -H "Content-Type: application/json" \
  -d '{"run_id":"20260305T124811Z","limit":5}'
```
Expected: `{"run_id":"...","table_count":5,"descriptions":[...]}`

---

### 5. Generate event-log recipes
```bash
curl -X POST http://localhost:7000/preprocessing/generate-recipes \
  -H "Content-Type: application/json" \
  -d '{"run_id":"20260305T124811Z"}'
```
Expected: `{"run_id":"...","recipe_count":10,"recipes":[{"table":"public.zeiterfassung","case_id_column":"lfdnr",...}]}`

---

### 6. Generate BI metadata
```bash
curl -X POST http://localhost:7000/preprocessing/generate-bi-metadata \
  -H "Content-Type: application/json" \
  -d '{"run_id":"20260305T124811Z"}'
```
Expected: `{"run_id":"...","measures":[...],"dimensions":[...],"date_columns":[...]}`

---

### 7. Run full pipeline (introspect + relationships + describe + recipes + BI)
```bash
curl -X POST http://localhost:7000/preprocessing/run-all \
  -H "Content-Type: application/json" \
  -d '{
    "run_relationship_inference": true,
    "run_table_descriptions": false,
    "run_recipes": true,
    "run_bi_metadata": true
  }'
```
Expected: `{"run_id":"...","status":"completed","steps_completed":["introspect","infer_relationships",...]}`

---

### 8. List past runs
```bash
curl http://localhost:7000/preprocessing/artifacts
```

---

### 9. Get specific artifact
```bash
curl http://localhost:7000/preprocessing/artifacts/20260305T124811Z/recipes.json
```

---

## Chatbot v2 (structured output)

### 10. Ask a BI question
```bash
curl -X POST http://localhost:7000/chat/v2 \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the top 5 projects by revenue?"}'
```
Expected:
```json
{
  "type": "table",
  "content": "| Project | Revenue | ...",
  "data": [{"Project":"...", "Revenue":"..."}],
  "visualization_spec": {"type":"bar","title":"...","x":"Project","y":"Revenue","data":[...]}
}
```

### 11. Ask a process mining question
```bash
curl -X POST http://localhost:7000/chat/v2 \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the dominant process transitions in the project lifecycle?"}'
```
Expected: `{"type":"list","content":"- ...\n- ...","data":null,"visualization_spec":null}`

### 12. Get chat context (what DB info is injected)
```bash
curl http://localhost:7000/chat/v2/context
```

---

## MCP tools (when fastmcp is installed, mounted at /mcp)

### 13. Schema introspect via MCP
```bash
curl -X POST http://localhost:7000/mcp/tools/schema_introspect \
  -H "Content-Type: application/json" \
  -d '{"skip_empty_tables": true}'
```

### 14. Safe SQL execution via MCP
```bash
curl -X POST http://localhost:7000/mcp/tools/execute_sql_safe \
  -H "Content-Type: application/json" \
  -d '{"sql":"SELECT table_name, row_estimate FROM pg_stat_user_tables ORDER BY row_estimate DESC LIMIT 10"}'
```

### 15. BI metrics via MCP
```bash
curl -X POST http://localhost:7000/mcp/tools/compute_bi_metrics \
  -H "Content-Type: application/json" \
  -d '{"sql":"SELECT status, COUNT(*) as count FROM public.kd GROUP BY status ORDER BY count DESC"}'
```
