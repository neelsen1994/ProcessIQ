"""
Interactive Heuristics-Net renderer.

pm4py's built-in hnet visualizer emits opaque UUID node titles, so the SVG it
produces can't be mapped back to activities/transitions on the frontend. This
module rebuilds the same retained graph (from ``heu_net.dependency_matrix`` +
``heu_net.dfg``) into a graphviz SVG with:

  * stable, decodable element ids (``a0``, ``a1`` … for nodes; ``a0->a1`` for
    edges) carried in each SVG group's ``<title>``;
  * edge ``penwidth`` scaled by relative frequency so dominant transitions are
    visibly thicker;
  * a sidecar ``meta`` dict mapping those ids back to activity names, raw
    frequencies and dependency scores — everything the frontend needs to wire
    click-to-drilldown without re-parsing the SVG geometry.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import graphviz

logger = logging.getLogger(__name__)

_START = "__start__"
_END = "__end__"


def _scale_penwidth(freq: int, fmax: int) -> float:
    """Map a frequency to a 1.0–7.0 stroke width (linear on sqrt to keep the
    long tail readable)."""
    if fmax <= 0:
        return 1.0
    import math
    norm = math.sqrt(freq) / math.sqrt(fmax)
    return round(1.0 + 6.0 * norm, 2)


def build_hnet_graph(
    heu_net: Any,
    dependency_threshold: float = 0.0,
) -> Dict[str, Any]:
    """Extract a renderable graph from a pm4py HeuristicsNet.

    Only edges with ``dependency >= dependency_threshold`` are kept. The
    heu_net's own mining threshold is an upper bound on what's available here;
    pass 0.0 to keep everything the net retained.
    """
    occurrences: Dict[str, int] = dict(getattr(heu_net, "activities_occurrences", {}) or {})
    dfg: Dict[Tuple[str, str], int] = dict(getattr(heu_net, "dfg", {}) or {})
    dep_matrix: Dict[str, Dict[str, float]] = {
        a: dict(targets) for a, targets in (getattr(heu_net, "dependency_matrix", {}) or {}).items()
    }

    start_acts = set()
    end_acts = set()
    for name, node in (getattr(heu_net, "nodes", {}) or {}).items():
        try:
            if node.is_start_activity:
                start_acts.add(name)
            if node.is_end_activity:
                end_acts.add(name)
        except Exception:  # noqa: BLE001
            pass

    edges: List[Dict[str, Any]] = []
    for src, targets in dep_matrix.items():
        for dst, dep in targets.items():
            if dep is None or dep < dependency_threshold:
                continue
            freq = int(dfg.get((src, dst), 0))
            edges.append({"from": src, "to": dst, "freq": freq, "dependency": round(float(dep), 4)})

    activities = sorted(occurrences.keys())
    return {
        "activities": activities,
        "occurrences": occurrences,
        "edges": edges,
        "start_activities": sorted(start_acts),
        "end_activities": sorted(end_acts),
    }


def render_svg(
    heu_net: Any,
    dependency_threshold: float = 0.0,
    bgcolor: str = "white",
    start_activities: Optional[Any] = None,  # dict {act: count} | list[str]
    end_activities: Optional[Any] = None,    # dict {act: count} | list[str]
) -> Tuple[str, Dict[str, Any]]:
    """Render the heuristics net to an interactive SVG.

    Returns ``(svg_string, meta)`` where ``meta`` maps the SVG element ids
    back to business semantics:

        meta = {
          "nodes": {"a0": {"activity": str, "count": int,
                            "is_start": bool, "is_end": bool}, ...},
          "edges": {"a0->a1": {"from": str, "to": str,
                               "freq": int, "dependency": float}, ...},
          "start_activities": [...],
          "end_activities": [...],
          "max_freq": int,
        }
    """
    graph = build_hnet_graph(heu_net, dependency_threshold)

    act_to_id: Dict[str, str] = {a: f"a{i}" for i, a in enumerate(graph["activities"])}
    occ = graph["occurrences"]

    # start/end may arrive as a dict {activity: count} (pm.get_start_activities)
    # or a plain list — normalise to (set, count-map). Fall back to the
    # heu_net's own flags when nothing was passed.
    def _norm(passed, fallback):
        if isinstance(passed, dict):
            return set(passed.keys()), {k: int(v) for k, v in passed.items()}
        if passed:
            return set(passed), {}
        return set(fallback), {}

    start_set, start_counts = _norm(start_activities, graph["start_activities"])
    end_set, end_counts = _norm(end_activities, graph["end_activities"])

    # Frequency ceiling spans regular edges *and* the start/end connector
    # frequencies, so penwidth scaling is consistent across the whole graph.
    fmax = max(
        [e["freq"] for e in graph["edges"]]
        + [c for c in start_counts.values()]
        + [c for c in end_counts.values()],
        default=0,
    )

    dot = graphviz.Digraph("hnet", format="svg")
    dot.attr(rankdir="TB", bgcolor=bgcolor)
    # Activity boxes — blue, matching the frontend legend ("Aktivität").
    dot.attr("node", shape="box", style="rounded,filled", fontname="Helvetica",
             fontsize="11", color="#42A5F5", fillcolor="#E3F2FD")
    dot.attr("edge", fontname="Helvetica", fontsize="9", color="#52606d")

    meta_nodes: Dict[str, Any] = {}
    for act, nid in act_to_id.items():
        count = int(occ.get(act, 0))
        dot.node(nid, label=f"{act}\n({count})")
        meta_nodes[nid] = {
            "activity": act, "count": count,
            "is_start": act in start_set, "is_end": act in end_set,
        }

    # Artificial start (green) / end (orange) marker nodes — the icons the
    # pm4py PNG showed. Named with sentinel ids so they're absent from
    # meta_nodes and therefore non-interactive on click.
    if start_set:
        dot.node(_START, label="", shape="circle", style="filled",
                 width="0.35", fixedsize="true", fillcolor="#4CAF50", color="#2E7D32")
    if end_set:
        dot.node(_END, label="", shape="doublecircle", style="filled",
                 width="0.30", fixedsize="true", fillcolor="#FF8C00", color="#E65100")

    meta_edges: Dict[str, Any] = {}
    for e in graph["edges"]:
        sid = act_to_id.get(e["from"])
        tid = act_to_id.get(e["to"])
        if not sid or not tid:
            continue
        pw = _scale_penwidth(e["freq"], fmax)
        dep = e["dependency"]
        shade = max(0, min(180, int(180 * (1.0 - dep))))  # darker = stronger dep
        color = f"#{shade:02x}{shade:02x}{shade:02x}"
        dot.edge(sid, tid, label=str(e["freq"]), penwidth=str(pw), color=color)
        meta_edges[f"{sid}->{tid}"] = {
            "kind": "transition",
            "from": e["from"], "to": e["to"],
            "freq": e["freq"], "dependency": dep, "penwidth": pw,
        }

    # Connector edges from the start marker into each start activity, and from
    # each end activity into the end marker (green / orange, like the PNG).
    # These are registered in meta_edges with kind "start"/"end" so a click can
    # resolve to "cases that start/end with this activity".
    for act in start_set:
        tid = act_to_id.get(act)
        if not tid:
            continue
        f = start_counts.get(act, 0)
        lbl = str(f) if f else ""
        dot.edge(_START, tid, label=lbl, penwidth=str(_scale_penwidth(f, fmax)),
                 color="#4CAF50")
        meta_edges[f"{_START}->{tid}"] = {
            "kind": "start", "activity": act, "freq": int(f),
        }
    for act in end_set:
        sid = act_to_id.get(act)
        if not sid:
            continue
        f = end_counts.get(act, 0)
        lbl = str(f) if f else ""
        dot.edge(sid, _END, label=lbl, penwidth=str(_scale_penwidth(f, fmax)),
                 color="#FF8C00")
        meta_edges[f"{sid}->{_END}"] = {
            "kind": "end", "activity": act, "freq": int(f),
        }

    svg_bytes = dot.pipe(format="svg")
    svg = svg_bytes.decode("utf-8")

    meta = {
        "nodes": meta_nodes,
        "edges": meta_edges,
        "start_activities": sorted(start_set),
        "end_activities": sorted(end_set),
        "max_freq": fmax,
        "dependency_threshold": dependency_threshold,
    }
    return svg, meta
