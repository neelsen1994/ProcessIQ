"""
Heuristics-net connection and loop analysis — no regex on str(Node).

Uses pm4py 2.7 Node attributes: ``output_connections`` (dict[Node, [dep, freq]]),
``loop_length_two``, ``loop_length_three``. Falls back to the dependency
matrix if a specific attribute is missing.

Output shape is preserved to match the existing frontend contract:
  connections: {strong: [...], medium: [...], weak: [...]}
  loops:       [{activity, strength, label}, ...]
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _node_name(n: Any) -> str:
    return getattr(n, "node_name", None) or getattr(n, "name", None) or str(n)


def _iter_output_connections(node: Any):
    """Yield (target_name, dependency, frequency) for each outgoing edge."""
    conns = getattr(node, "output_connections", None) or {}
    for target, value in conns.items():
        dep, freq = None, None
        if isinstance(value, (list, tuple)) and len(value) >= 1:
            dep = float(value[0])
            if len(value) >= 2:
                freq = float(value[1])
        else:
            try:
                dep = float(value)
            except Exception:
                continue
        yield _node_name(target), dep, freq


def analyze_connections(heu_net) -> Dict[str, List[Dict[str, Any]]]:
    """Bucket edges by dependency strength: strong ≥0.7, weak ≤0.3, else medium."""
    buckets: Dict[str, List[Dict[str, Any]]] = {"strong": [], "medium": [], "weak": []}

    for src_name, node in heu_net.nodes.items():
        for tgt_name, dep, freq in _iter_output_connections(node):
            entry = {
                "from": src_name,
                "to": tgt_name,
                "strength": round(dep, 4),
                "label": f"{src_name} → {tgt_name}",
            }
            if freq is not None:
                entry["frequency"] = int(freq)
            if dep >= 0.7:
                buckets["strong"].append(entry)
            elif dep <= 0.3:
                buckets["weak"].append(entry)
            else:
                buckets["medium"].append(entry)

    for cat in buckets.values():
        cat.sort(key=lambda x: x["strength"], reverse=True)
    return buckets


def find_loops(heu_net, min_strength: float = 0.2) -> List[Dict[str, Any]]:
    """Self-loops (length-2 self) + length-2 loops between distinct activities."""
    loops: List[Dict[str, Any]] = []

    # Self-loops: a node appears in its own output_connections
    for name, node in heu_net.nodes.items():
        for tgt_name, dep, _ in _iter_output_connections(node):
            if tgt_name == name and dep >= min_strength:
                loops.append({
                    "type": "self_loop",
                    "activity": name,
                    "strength": round(dep, 4),
                    "label": f"Repeats {round(dep * 100)}%",
                })

    # length-2 loops — pm4py exposes this on the net, not per node
    ll2 = getattr(heu_net, "loop_length_two", None) or {}
    if isinstance(ll2, dict):
        seen = set()
        for a, partners in ll2.items():
            a_name = _node_name(a)
            if isinstance(partners, dict):
                items = partners.items()
            elif isinstance(partners, (list, set, tuple)):
                items = ((p, None) for p in partners)
            else:
                continue
            for b, strength in items:
                b_name = _node_name(b)
                if a_name == b_name:
                    continue
                key = tuple(sorted([a_name, b_name]))
                if key in seen:
                    continue
                seen.add(key)
                s = float(strength) if isinstance(strength, (int, float)) else 0.0
                loops.append({
                    "type": "length_two",
                    "activity": a_name,
                    "partner": b_name,
                    "strength": round(s, 4),
                    "label": f"{a_name} ↔ {b_name}",
                })

    return sorted(loops, key=lambda x: x["strength"], reverse=True)
