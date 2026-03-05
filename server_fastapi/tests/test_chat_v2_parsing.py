"""Unit tests for chat_v2 response parsing (no FastAPI or Ollama needed)."""
import json
import re
from typing import Any, Dict, List, Optional


# ─── Inline copies of the parsing functions ───────────────────────────────────

def extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    matches = re.findall(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


def strip_json_block(text: str) -> str:
    return re.sub(r"\s*```json\s*.*?\s*```\s*$", "", text, flags=re.DOTALL).strip()


def detect_type(text: str, json_meta: Optional[Dict[str, Any]]) -> str:
    if json_meta:
        rt = json_meta.get("response_type", "")
        if rt in {"text", "table", "list", "visualization", "mixed"}:
            return rt
    if "|" in text and "---" in text:
        return "table"
    if re.search(r"^\s*[-*]\s", text, re.MULTILINE):
        return "list"
    return "text"


def markdown_table_to_data(content: str) -> Optional[List[Dict[str, Any]]]:
    lines = [l.strip() for l in content.split("\n") if "|" in l]
    if len(lines) < 2:
        return None
    headers = [h.strip() for h in lines[0].split("|") if h.strip()]
    rows = []
    for line in lines[2:]:
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if len(cells) == len(headers):
            rows.append(dict(zip(headers, cells)))
    return rows if rows else None


# ─── Tests ────────────────────────────────────────────────────────────────────

TABLE_RESPONSE = (
    "| Project | Revenue | Status |\n"
    "|---------|---------|--------|\n"
    "| Proj A  | 12000   | Active |\n"
    "| Proj B  | 8500    | Done   |\n\n"
    '```json\n'
    '{"response_type": "table", "visualization_spec": {"type": "bar", "title": "Revenue", "x": "Project", "y": "Revenue", "data": []}}\n'
    "```"
)

LIST_RESPONSE = (
    "Key bottlenecks:\n"
    "- Invoice creation to approval: avg 3.2 days\n"
    "- Approval to payment: avg 7.8 days\n\n"
    '```json\n{"response_type": "list", "visualization_spec": null}\n```'
)

TEXT_RESPONSE = "BPM is a systematic approach to managing and improving business processes."


def test_table():
    meta = extract_json_block(TABLE_RESPONSE)
    content = strip_json_block(TABLE_RESPONSE)
    rtype = detect_type(content, meta)
    data = markdown_table_to_data(content)

    assert rtype == "table", f"Expected 'table', got '{rtype}'"
    assert meta is not None
    assert meta["visualization_spec"]["type"] == "bar"
    assert data is not None
    assert len(data) == 2
    assert data[0]["Project"] == "Proj A"
    print("test_table PASSED")


def test_list():
    meta = extract_json_block(LIST_RESPONSE)
    content = strip_json_block(LIST_RESPONSE)
    rtype = detect_type(content, meta)

    assert rtype == "list", f"Expected 'list', got '{rtype}'"
    assert "bottlenecks" in content
    assert meta["visualization_spec"] is None
    print("test_list PASSED")


def test_text():
    rtype = detect_type(TEXT_RESPONSE, None)
    assert rtype == "text", f"Expected 'text', got '{rtype}'"
    print("test_text PASSED")


def test_strip_json_block():
    stripped = strip_json_block(TABLE_RESPONSE)
    assert "```json" not in stripped
    assert "response_type" not in stripped
    assert "Proj A" in stripped
    print("test_strip_json_block PASSED")


if __name__ == "__main__":
    test_table()
    test_list()
    test_text()
    test_strip_json_block()
    print("\nAll chat_v2 parsing tests PASSED")
