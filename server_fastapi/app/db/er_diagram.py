"""
ER diagram HTML builder.

Uses introspect_schema() + infer_relationships() to build an interactive
vis.js network via pyvis.  Produces a self-contained HTML string that:

  * is browsable offline (the downloadable artifact),
  * posts a message to the parent window on node click so the React app
    can intercept it and show a MUI Dialog of rows,
  * optionally embeds top-N rows per table for fully offline use.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from pyvis.network import Network

from app.db.schema import introspect_schema
from app.db.relationships import infer_relationships


# ─── JSON encoding ────────────────────────────────────────────────────────────

def _json_default(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        try:
            return bytes(v).decode("utf-8", errors="replace")
        except Exception:
            return repr(v)
    return str(v)


# ─── Row sampling ─────────────────────────────────────────────────────────────

def fetch_table_rows(
    conn, schema: str, table: str, limit: int = 100
) -> Dict[str, Any]:
    cur = conn.cursor()
    try:
        cur.execute(f'SELECT * FROM "{schema}"."{table}" LIMIT {int(limit)}')
        cols = [d[0] for d in cur.description]
        rows = [
            {c: v for c, v in zip(cols, r)}
            for r in cur.fetchall()
        ]
        return {"columns": cols, "rows": rows}
    finally:
        cur.close()


def _sample_all_tables(
    conn, tables: List[Dict[str, Any]], limit: int
) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for t in tables:
        key = f"{t['schema']}.{t['table']}"
        try:
            out[key] = fetch_table_rows(conn, t["schema"], t["table"], limit)
        except Exception as exc:
            out[key] = {"columns": [], "rows": [], "error": str(exc)}
    return out


# ─── Pyvis network ────────────────────────────────────────────────────────────

_EDGE_STYLE = {
    "declared_fk":          {"color": "#1976d2", "dashes": False, "width": 2.0},
    "inferred_name_match":  {"color": "#7b1fa2", "dashes": [6, 4], "width": 1.5},
    "inferred_pattern_match": {"color": "#9e9e9e", "dashes": [2, 4], "width": 1.0},
    "inferred_data_match":  {"color": "#2e7d32", "dashes": [6, 2], "width": 1.8},
}


def _node_title(table: Dict[str, Any]) -> str:
    cols = table.get("columns_meta") or []
    pk = set(table.get("primary_key") or [])
    fk_cols = {fk.get("column") for fk in (table.get("foreign_keys") or [])}
    parts = [f"<b>{table['schema']}.{table['table']}</b>"]
    rc = table.get("row_count")
    if rc is not None and rc >= 0:
        parts.append(f"rows: {rc:,}")
    parts.append("<br><b>Columns:</b>")
    for c in cols[:25]:
        name = c["name"]
        marker = ""
        if name in pk:
            marker = " 🔑"
        elif name in fk_cols:
            marker = " 🔗"
        parts.append(f"• {name} : {c.get('data_type', '')}{marker}")
    if len(cols) > 25:
        parts.append(f"… (+{len(cols) - 25} more)")
    return "<br>".join(parts)


def _build_network(
    tables: List[Dict[str, Any]], relationships: Dict[str, Any]
) -> tuple[Network, Dict[str, str]]:
    """Build the vis.js network and return (net, edge_id -> edge_type map)."""
    net = Network(
        height="100vh",
        width="100%",
        bgcolor="#ffffff",
        font_color="#222",
        directed=True,
        cdn_resources="in_line",
    )
    net.barnes_hut(
        gravity=-8000, central_gravity=0.2, spring_length=160,
        spring_strength=0.04, damping=0.09,
    )

    table_idx = {f"{t['schema']}.{t['table']}": t for t in tables}

    nodes_in_graph = set(relationships.get("nodes") or [])
    for key in sorted(set(table_idx.keys()) | nodes_in_graph):
        t = table_idx.get(key)
        if t is None:
            schema, table = key.split(".", 1)
            label = f"{schema}.{table}"
            title = label
        else:
            label = f"{t['schema']}.{t['table']}"
            title = _node_title(t)

        net.add_node(
            key,
            label=label,
            title=title,
            shape="box",
            color={"background": "#e3f2fd", "border": "#1976d2"},
            font={"face": "monospace", "size": 14},
        )

    edge_type_map: Dict[str, str] = {}
    for i, e in enumerate(relationships.get("edges") or []):
        style = _EDGE_STYLE.get(e["type"], _EDGE_STYLE["inferred_pattern_match"])
        label = f"{e['from_column']} → {e['to_column']}"
        tip = (
            f"{e['from_table']}.{e['from_column']} → "
            f"{e['to_table']}.{e['to_column']}<br>"
            f"type: {e['type']}<br>confidence: {e['confidence']}"
        )
        edge_id = f"e{i}"
        edge_type_map[edge_id] = e["type"]
        net.add_edge(
            e["from_table"],
            e["to_table"],
            id=edge_id,
            title=tip,
            label=label,
            color=style["color"],
            dashes=style["dashes"],
            width=style["width"],
            arrows="to",
            font={"size": 10, "align": "middle", "color": "#555"},
        )

    net.set_options(
        """
        {
          "interaction": {"hover": true, "tooltipDelay": 150, "navigationButtons": true},
          "physics": {
            "enabled": true,
            "solver": "barnesHut",
            "barnesHut": {
              "gravitationalConstant": -8000,
              "centralGravity": 0.2,
              "springLength": 160,
              "springConstant": 0.04,
              "damping": 0.4,
              "avoidOverlap": 0.5
            },
            "stabilization": {
              "enabled": true,
              "iterations": 400,
              "updateInterval": 25,
              "fit": true
            },
            "minVelocity": 0.75,
            "timestep": 0.4
          }
        }
        """
    )
    return net, edge_type_map


# ─── Public builder ───────────────────────────────────────────────────────────

def _legend_row(edge_type: str, swatch_svg: str, label_html: str) -> str:
    return (
        f'<label data-edge-type="{edge_type}" '
        f'style="display:flex;align-items:center;gap:8px;margin:4px 0;cursor:pointer">'
        f'<input type="checkbox" class="er-legend-cb" data-edge-type="{edge_type}" checked />'
        f'{swatch_svg}<span>{label_html}</span>'
        f'</label>'
    )


_LEGEND_HTML = (
    '<div id="er-legend" style="position:fixed;top:12px;left:12px;background:rgba(255,255,255,0.95);'
    'border:1px solid #ccc;border-radius:6px;padding:10px 12px;font-family:sans-serif;'
    'font-size:12px;z-index:9998;box-shadow:0 2px 6px rgba(0,0,0,0.08);min-width:240px">'
    '<div style="font-weight:600;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center">'
    '<span>Edge types</span>'
    '<span id="er-legend-toggle" style="cursor:pointer;color:#888;user-select:none" title="Hide">−</span>'
    '</div>'
    '<div id="er-legend-body">'
    + _legend_row(
        "declared_fk",
        '<svg width="40" height="10"><line x1="0" y1="5" x2="40" y2="5" stroke="#1976d2" stroke-width="2.5"/></svg>',
        'Declared FK <span style="color:#888">(DB constraint)</span>',
    )
    + _legend_row(
        "inferred_data_match",
        '<svg width="40" height="10"><line x1="0" y1="5" x2="40" y2="5" stroke="#2e7d32" stroke-width="2" stroke-dasharray="6 2"/></svg>',
        'Data-validated <span style="color:#888">(row overlap)</span>',
    )
    + _legend_row(
        "inferred_name_match",
        '<svg width="40" height="10"><line x1="0" y1="5" x2="40" y2="5" stroke="#7b1fa2" stroke-width="1.8" stroke-dasharray="6 4"/></svg>',
        'Inferred (name match)',
    )
    + _legend_row(
        "inferred_pattern_match",
        '<svg width="40" height="10"><line x1="0" y1="5" x2="40" y2="5" stroke="#9e9e9e" stroke-width="1.2" stroke-dasharray="2 4"/></svg>',
        'Inferred (fuzzy pattern)',
    )
    + '</div>'
    '<div id="er-physics-status" style="margin-top:8px;padding-top:6px;border-top:1px solid #eee;color:#888;font-size:11px">'
    'Stabilizing layout…'
    '</div>'
    '</div>'
)

_CLICK_SCRIPT_TEMPLATE = """
<script>
(function () {
  var EMBEDDED_ROWS = __EMBEDDED_ROWS__;
  var EDGE_TYPE_MAP = __EDGE_TYPE_MAP__;
  var FILTER_MODE = __FILTER_MODE__;
  var ACTIVE_TYPES = __ACTIVE_TYPES__;

  function onReady(cb) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", cb);
    } else { cb(); }
  }

  function edgeIdsOfType(type) {
    var ids = [];
    for (var id in EDGE_TYPE_MAP) {
      if (EDGE_TYPE_MAP[id] === type) ids.push(id);
    }
    return ids;
  }

  function setTypeVisibility(type, visible) {
    if (typeof network === "undefined" || !network.body || !network.body.data) return;
    var ds = network.body.data.edges;
    var ids = edgeIdsOfType(type);
    if (ids.length === 0) return;
    ds.update(ids.map(function (id) { return { id: id, hidden: !visible }; }));
  }

  function installLegendToggle() {
    var tog = document.getElementById("er-legend-toggle");
    var body = document.getElementById("er-legend-body");
    if (tog && body) {
      tog.addEventListener("click", function () {
        var hidden = body.style.display === "none";
        body.style.display = hidden ? "" : "none";
        tog.textContent = hidden ? "−" : "+";
      });
    }

    var cbs = document.querySelectorAll(".er-legend-cb");
    for (var i = 0; i < cbs.length; i++) {
      var cb = cbs[i];
      var t = cb.getAttribute("data-edge-type");
      var isActive = ACTIVE_TYPES.indexOf(t) !== -1;
      cb.checked = isActive;
      if (FILTER_MODE === "all") {
        cb.disabled = false;
        cb.addEventListener("change", (function (type) {
          return function (ev) { setTypeVisibility(type, ev.target.checked); };
        })(t));
      } else {
        cb.disabled = true;
        var lbl = cb.closest("label");
        if (lbl) { lbl.style.cursor = "default"; lbl.style.opacity = isActive ? "1" : "0.45"; }
      }
    }
  }

  function waitForNetwork() {
    if (typeof network !== "undefined" && network && network.on) {
      network.on("stabilizationIterationsDone", function () {
        network.setOptions({ physics: { enabled: false } });
        var s = document.getElementById("er-physics-status");
        if (s) { s.textContent = "Layout frozen — drag nodes to rearrange"; }
      });

      network.on("click", function (params) {
        if (!params.nodes || params.nodes.length === 0) return;
        var nodeId = params.nodes[0];
        var parts = nodeId.split(".");
        var schema = parts[0];
        var table = parts.slice(1).join(".");
        var payload = {
          type: "er-table-click",
          nodeId: nodeId,
          schema: schema,
          table: table
        };
        if (EMBEDDED_ROWS && EMBEDDED_ROWS[nodeId]) {
          payload.rows = EMBEDDED_ROWS[nodeId];
        }
        try {
          window.parent.postMessage(payload, "*");
        } catch (e) { /* no parent */ }

        if (window.parent === window && payload.rows) {
          renderStandaloneRows(nodeId, payload.rows);
        }
      });
    } else {
      setTimeout(waitForNetwork, 100);
    }
  }

  function renderStandaloneRows(nodeId, data) {
    var panel = document.getElementById("er-rows-panel");
    if (!panel) {
      panel = document.createElement("div");
      panel.id = "er-rows-panel";
      panel.style.cssText = "position:fixed;right:0;top:0;width:45%;height:100%;"
        + "background:#fff;border-left:1px solid #ccc;overflow:auto;"
        + "padding:12px;font-family:sans-serif;z-index:9999;"
        + "box-shadow:-2px 0 6px rgba(0,0,0,0.1)";
      document.body.appendChild(panel);
    }
    var cols = data.columns || [];
    var rows = data.rows || [];
    var html = '<div style="display:flex;justify-content:space-between;align-items:center">'
      + '<h3 style="margin:0">' + nodeId + '</h3>'
      + '<button onclick="document.getElementById(\\'er-rows-panel\\').remove()" '
      + 'style="border:none;background:#eee;padding:4px 10px;cursor:pointer">Close</button>'
      + '</div><p style="color:#666;margin:6px 0">' + rows.length + ' rows</p>'
      + '<div style="overflow:auto;max-height:calc(100% - 80px)">'
      + '<table style="border-collapse:collapse;font-size:12px"><thead><tr>';
    cols.forEach(function (c) {
      html += '<th style="border:1px solid #ddd;padding:4px;background:#f5f5f5;text-align:left">'
        + c + '</th>';
    });
    html += '</tr></thead><tbody>';
    rows.forEach(function (r) {
      html += '<tr>';
      cols.forEach(function (c) {
        var v = r[c];
        html += '<td style="border:1px solid #eee;padding:4px">'
          + (v === null || v === undefined ? '<em style="color:#aaa">null</em>' : String(v))
          + '</td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table></div>';
    panel.innerHTML = html;
  }

  onReady(function () {
    installLegendToggle();
    waitForNetwork();
  });
})();
</script>
"""


# Filter name (from UI) → (inference mode, allowed edge types).
# "all" uses validated mode to populate all 4 types; individual filters
# use the cheapest mode that produces that specific edge type.
FILTER_SPECS: Dict[str, Dict[str, Any]] = {
    "all": {
        "mode": "validated",
        "types": {"declared_fk", "inferred_data_match",
                  "inferred_name_match", "inferred_pattern_match"},
    },
    "declared_fk": {
        "mode": "declared_only",
        "types": {"declared_fk"},
    },
    "data_validated": {
        "mode": "validated",
        "types": {"inferred_data_match"},
    },
    "name_match": {
        "mode": "inferred",
        "types": {"inferred_name_match"},
    },
    "fuzzy_pattern": {
        "mode": "inferred",
        "types": {"inferred_pattern_match"},
    },
}


def _render_er_html(
    tables: List[Dict[str, Any]],
    relationships: Dict[str, Any],
    *,
    filter_name: str,
    allowed_types: set,
    embedded: Optional[Dict[str, Any]] = None,
) -> str:
    """Compose the final HTML from already-loaded tables + relationships."""
    all_edges = relationships.get("edges") or []
    filtered_edges = [e for e in all_edges if e["type"] in allowed_types]
    relationships = {**relationships, "edges": filtered_edges}

    net, edge_type_map = _build_network(tables, relationships)
    html = net.generate_html(notebook=False)

    embedded_json = (
        json.dumps(embedded, default=_json_default) if embedded else "null"
    )
    edge_map_json = json.dumps(edge_type_map)
    active_types_json = json.dumps(sorted(allowed_types))
    script = (
        _CLICK_SCRIPT_TEMPLATE
        .replace("__EMBEDDED_ROWS__", embedded_json)
        .replace("__EDGE_TYPE_MAP__", edge_map_json)
        .replace("__FILTER_MODE__", json.dumps(filter_name))
        .replace("__ACTIVE_TYPES__", active_types_json)
    )
    extras = _LEGEND_HTML + script

    if "</body>" in html:
        html = html.replace("</body>", extras + "\n</body>")
    else:
        html += extras

    return html


def build_er_html(
    conn,
    *,
    filter_name: str = "all",
    embed_rows: bool = False,
    rows_per_table: int = 100,
    skip_empty_tables: bool = True,
) -> str:
    """
    Build a self-contained HTML string for the ER diagram (live PG connection).
    """
    spec = FILTER_SPECS.get(filter_name)
    if spec is None:
        raise ValueError(
            f"filter_name must be one of {list(FILTER_SPECS)}, got {filter_name!r}"
        )
    mode = spec["mode"]
    allowed_types = spec["types"]

    tables = introspect_schema(conn, skip_empty_tables=skip_empty_tables)
    relationships = infer_relationships(
        tables, mode=mode, conn=conn if mode == "validated" else None
    )

    embedded: Optional[Dict[str, Any]] = None
    if embed_rows:
        embedded = _sample_all_tables(conn, tables, rows_per_table)

    return _render_er_html(
        tables,
        relationships,
        filter_name=filter_name,
        allowed_types=allowed_types,
        embedded=embedded,
    )


def build_er_html_from_artifacts(
    tables: List[Dict[str, Any]],
    relationships: Dict[str, Any],
    *,
    filter_name: str = "all",
    embedded: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Build the ER diagram from pre-loaded artifacts (introspect.json /
    relationships.json) — used for partners whose schema is not introspected
    live (e.g. Ahrenfeld, where the source DB is Firebird).
    """
    spec = FILTER_SPECS.get(filter_name)
    if spec is None:
        raise ValueError(
            f"filter_name must be one of {list(FILTER_SPECS)}, got {filter_name!r}"
        )
    return _render_er_html(
        tables,
        relationships,
        filter_name=filter_name,
        allowed_types=spec["types"],
        embedded=embedded,
    )
