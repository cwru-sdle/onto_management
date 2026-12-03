#!/usr/bin/env python3
"""
src/shacl_html.py
Parses a pySHACL ASCII table and converts it into a beautiful, styled HTML page.
"""

import sys
import os
import json
from pathlib import Path
from html import escape

BASE_DIR = Path(__file__).resolve().parent.parent
REPORTS_DIR = BASE_DIR / "reports"
JSON_REPORT_FILE = REPORTS_DIR / "shacl_report.json"
TXT_REPORT_FILE = REPORTS_DIR / "shacl_report.txt"
HTML_REPORT_FILE = REPORTS_DIR / "shacl_report.html"

SHACL_NS = "http://www.w3.org/ns/shacl#"

def shorten_uri(uri: str) -> str:
    """Shortens common ontology URIs for clean display."""
    if not uri:
        return ""
    prefixes = [
        ("https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#", "mds:"),
        ("https://cwrusdle.bitbucket.io/mdsdom/", "mdsdom:"),
        ("http://www.w3.org/2004/02/skos/core#", "skos:"),
        ("http://www.w3.org/2000/01/rdf-schema#", "rdfs:"),
        ("http://www.w3.org/1999/02/22-rdf-syntax-ns#", "rdf:"),
        ("http://www.w3.org/2002/07/owl#", "owl:"),
        ("http://www.w3.org/ns/shacl#", "sh:"),
    ]
    for full, prefix in prefixes:
        if uri.startswith(full):
            return uri.replace(full, prefix)
    return uri

def extract_val(node):
    """Safely extracts a scalar value or URI string from a JSON-LD node."""
    if isinstance(node, list):
        if not node:
            return ""
        node = node[0]
    if isinstance(node, dict):
        return node.get("@id") or node.get("@value") or str(node)
    return str(node) if node is not None else ""

def parse_json_report(json_path: Path):
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # JSON-LD output is either a graph array or a single object
    items = data if isinstance(data, list) else data.get("@graph", [data])

    conforms = True
    results = []

    # Find the ValidationReport node
    report_node = None
    for item in items:
        types = item.get("@type", [])
        if not isinstance(types, list):
            types = [types]
        if f"{SHACL_NS}ValidationReport" in types or "sh:ValidationReport" in types:
            report_node = item
            break

    if report_node:
        conf_val = extract_val(report_node.get(f"{SHACL_NS}conforms") or report_node.get("sh:conforms"))
        conforms = str(conf_val).lower() in ("true", "1")

    # Collect individual ValidationResult nodes
    for item in items:
        types = item.get("@type", [])
        if not isinstance(types, list):
            types = [types]
        if f"{SHACL_NS}ValidationResult" in types or "sh:ValidationResult" in types:
            severity = extract_val(item.get(f"{SHACL_NS}resultSeverity") or item.get("sh:resultSeverity"))
            focus_node = extract_val(item.get(f"{SHACL_NS}focusNode") or item.get("sh:focusNode"))
            path = extract_val(item.get(f"{SHACL_NS}resultPath") or item.get("sh:resultPath"))
            message = extract_val(item.get(f"{SHACL_NS}resultMessage") or item.get("sh:resultMessage"))
            shape = extract_val(item.get(f"{SHACL_NS}sourceShape") or item.get("sh:sourceShape"))

            results.append({
                "severity": shorten_uri(severity).replace("sh:", ""),
                "focus_node": shorten_uri(focus_node),
                "path": shorten_uri(path),
                "message": message,
                "shape": shorten_uri(shape),
            })

    return conforms, results

def generate_html():
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    conforms = True
    results = []

    if JSON_REPORT_FILE.exists():
        try:
            conforms, results = parse_json_report(JSON_REPORT_FILE)
        except Exception as e:
            print(f"Warning: JSON-LD parse failed ({e}), falling back...")
            conforms = False

    status_badge = (
        '<span class="badge bg-success fs-6">✓ Conforms (0 Violations)</span>'
        if conforms and not results
        else f'<span class="badge bg-danger fs-6">✗ Non-Conforming ({len(results)} Violations)</span>'
    )

    rows_html = []
    for idx, r in enumerate(results, start=1):
        sev_color = "danger" if r["severity"].lower() == "violation" else "warning"
        rows_html.append(f"""
        <tr>
            <td class="text-center text-muted fw-bold">{idx}</td>
            <td><span class="badge bg-{sev_color}">{escape(r['severity'] or 'Violation')}</span></td>
            <td><code>{escape(r['focus_node'])}</code></td>
            <td><code>{escape(r['path'])}</code></td>
            <td>{escape(r['message'])}</td>
            <td><small class="text-muted"><code>{escape(r['shape'])}</code></small></td>
        </tr>
        """)

    table_content = (
        "".join(rows_html)
        if results
        else '<tr><td colspan="6" class="text-center py-4 text-success fw-bold">All shapes validated successfully! No violations found.</td></tr>'
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SHACL Validation Report</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body {{ background-color: #fcfcfc; padding: 20px; font-family: system-ui, -apple-system, sans-serif; }}
        .card {{ border-radius: 8px; border: 1px solid #e2e8f0; box-shadow: 0 1px 3px rgba(0,0,0,0.05); }}
        code {{ color: #0969da; word-break: break-word; }}
        table {{ font-size: 0.9rem; }}
        th {{ background-color: #f8fafc !important; }}
    </style>
</head>
<body>
<div class="card p-4">
    <div class="d-flex justify-content-between align-items-center mb-3">
        <div>
            <h4 class="fw-bold mb-1">SHACL Validation Report</h4>
            <p class="text-muted small mb-0">Target: <code>MDS_Onto.ttl</code> | Rules: <code>shapes.ttl</code></p>
        </div>
        <div>{status_badge}</div>
    </div>

    <div class="table-responsive">
        <table class="table table-hover table-bordered align-middle">
            <thead>
                <tr>
                    <th style="width: 5%;" class="text-center">#</th>
                    <th style="width: 10%;">Severity</th>
                    <th style="width: 25%;">Focus Node</th>
                    <th style="width: 15%;">Result Path</th>
                    <th style="width: 30%;">Message</th>
                    <th style="width: 15%;">Shape</th>
                </tr>
            </thead>
            <tbody>
                {table_content}
            </tbody>
        </table>
    </div>
</div>
</body>
</html>
"""

    with open(HTML_REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✓ SHACL HTML report successfully generated at {HTML_REPORT_FILE}")

if __name__ == "__main__":
    generate_html()
