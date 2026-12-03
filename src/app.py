"""
src/app.py
Unified Flask Ingestion Portal for Single Terms and Bulk .ttl Submissions.
Supports mds:inDomain routing, PascalCase discovery, and multi-domain updates.
"""

import os
import subprocess
from pathlib import Path
from flask import Flask, request, render_template_string, redirect, url_for, flash, send_from_directory
from rdflib import Graph, Namespace, URIRef, Literal, RDF, RDFS, OWL
from rdflib.namespace import SKOS
import pyshacl

from bulk_ingest import analyze_bulk_file, commit_bulk_terms, to_pascal_case, resolve_domain_target

app = Flask(__name__)
app.secret_key = "mds_onto_secret_dev_key"

# Anchor all paths relative to onto_management root directory:
BASE_DIR = Path(__file__).resolve().parent.parent

DOMAINS_DIR = BASE_DIR / "domains"
SHAPES_FILE = BASE_DIR / "shapes.ttl"
UPLOAD_FOLDER = BASE_DIR/ "uploads"
UPLOAD_FOLDER.mkdir(exist_ok=True)
REPORTS_DIR = BASE_DIR / "reports"
REPORTS_DIR.mkdir(exist_ok=True)

MDS = Namespace("https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#")
MDSDOM = Namespace("https://cwrusdle.bitbucket.io/mdsdom/")

STANDARD_PREFIXES = {
    "mds": MDS,
    "mdsdom": MDSDOM,
    "owl": OWL,
    "rdfs": RDFS,
    "skos": SKOS,
    "rdf": RDF
}

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>MDS-Onto Ingestion & Staging Portal</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body { background-color: #f8f9fa; }
        .card { border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.05); }
        .badge-metric { font-size: 0.85em; }
        .diff-old { background-color: #ffeef0; color: #b31d28; text-decoration: line-through; padding: 2px 4px; border-radius: 4px; }
        .diff-new { background-color: #e6ffed; color: #22863a; padding: 2px 4px; border-radius: 4px; }
    </style>
</head>
<body class="py-4">
<div class="container">
    <div class="d-flex justify-content-between align-items-center mb-4">
        <div>
            <h2 class="fw-bold mb-0">MDS-Onto Manager</h2>
            <p class="text-muted">Single Term Submission & Multi-Domain Bulk Ingestion</p>
        </div>
        <span class="badge bg-primary px-3 py-2 fs-6">Status: Operational</span>
    </div>

    {% with messages = get_flashed_messages(with_categories=true) %}
        {% if messages %}
            {% for category, message in messages %}
                <div class="alert alert-{{ category }} alert-dismissible fade show" role="alert">
                    {{ message }}
                    <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                </div>
            {% endfor %}
        {% endif %}
    {% endwith %}

    <ul class="nav nav-pills mb-4" id="pills-tab" role="tablist">
        <li class="nav-item" role="presentation">
            <button class="nav-link {% if not report %}active{% endif %}" id="pills-single-tab" data-bs-toggle="pill" data-bs-target="#pills-single" type="button">Single Term Submission</button>
        </li>
        <li class="nav-item" role="presentation">
            <button class="nav-link {% if report %}active{% endif %}" id="pills-bulk-tab" data-bs-toggle="pill" data-bs-target="#pills-bulk" type="button">Bulk Turtle Submission</button>
        </li>
        <li class="nav-item" role="presentation">
            <button class="nav-link" id="pills-shacl-tab" data-bs-toggle="pill" data-bs-target="#pills-shacl" type="button">SHACL Report</button>
        </li>
    </ul>

    <div class="tab-content" id="pills-tabContent">
        <!-- SINGLE TERM FORM -->
        <div class="tab-pane fade {% if not report %}show active{% endif %}" id="pills-single" role="tabpanel">
            <div class="card p-4">
                <h4 class="card-title mb-3">Submit Individual Term</h4>
                <form action="submit-single" method="POST">
                    <div class="row g-3">
                        <div class="col-md-6">
                            <label class="form-label fw-bold">Term Identifier (PascalCase)</label>
                            <input type="text" name="term_id" class="form-control" placeholder="e.g. DifferentialScanningCalorimetry" required>
                        </div>
                        <div class="col-md-6">
                            <label class="form-label fw-bold">Human Label</label>
                            <input type="text" name="label" class="form-control" placeholder="e.g. Differential Scanning Calorimetry (DSC)" required>
                        </div>
                        <div class="col-md-6">
                            <label class="form-label fw-bold">Superclass (rdfs:subClassOf)</label>
                            <input type="text" name="superclass" class="form-control" placeholder="mds:CharacterizationInstrument" required>
                        </div>
                        <div class="col-md-6">
                            <label class="form-label fw-bold">Domain(s) (comma-separated for multi-domain)</label>
                            <input type="text" name="in_domain" class="form-control" placeholder="e.g. EnerMat, Characterization">
                            <small class="text-muted">Separate multiple domains with commas. If left blank, defaults to General.</small>
                        </div>
                        <div class="col-12">
                            <label class="form-label fw-bold">SKOS Definition</label>
                            <textarea name="definition" rows="3" class="form-control" placeholder="Scientific definition..." required></textarea>
                        </div>
                        <div class="col-12">
                            <button type="submit" class="btn btn-primary px-4">Validate & Commit Term</button>
                        </div>
                    </div>
                </form>
            </div>
        </div>

        <!-- BULK UPLOAD & DIFF ENGINE -->
        <div class="tab-pane fade {% if report %}show active{% endif %}" id="pills-bulk" role="tabpanel">
            <div class="card p-4 mb-4">
                <h4 class="card-title mb-3">Bulk Turtle Staging & Audit</h4>
                <p class="text-muted small">Upload a <code>.ttl</code> file. Checks for existing terms across <strong>all</strong> domain files. If a term specifies multiple <code>mds:inDomain</code> predicates, all corresponding <code>.ttl</code> files will be updated.</p>
                <form action="upload-bulk" method="POST" enctype="multipart/form-data">
                    <div class="row g-3 align-items-end">
                        <div class="col-md-9">
                            <label class="form-label fw-bold">Select Turtle (.ttl) File</label>
                            <input type="file" name="ttl_file" class="form-control" accept=".ttl" required>
                        </div>
                        <div class="col-md-3">
                            <button type="submit" class="btn btn-dark w-100">Upload & Analyze</button>
                        </div>
                    </div>
                </form>
            </div>

            {% if report %}
            <div class="card p-4 border-primary">
                <h4 class="card-title text-primary mb-3">Staging Report: <code>{{ uploaded_filename }}</code></h4>

                <form action="commit-bulk" method="POST">
                    <input type="hidden" name="file_path" value="{{ staged_file_path }}">

                    <!-- Summary KPI Cards -->
                    <div class="row g-3 mb-4 text-center">
                        <div class="col-md-3">
                            <div class="p-3 bg-light border rounded">
                                <div class="fs-4 fw-bold text-success">{{ report.new_terms_existing_domain|length }}</div>
                                <div class="text-muted small">New (Existing Domains)</div>
                            </div>
                        </div>
                        <div class="col-md-3">
                            <div class="p-3 bg-light border rounded">
                                <div class="fs-4 fw-bold text-info">{{ report.new_terms_new_domain|length }}</div>
                                <div class="text-muted small">New (New Domains to Create)</div>
                            </div>
                        </div>
                        <div class="col-md-3">
                            <div class="p-3 bg-light border rounded">
                                <div class="fs-4 fw-bold text-secondary">{{ report.safe_additions|length }}</div>
                                <div class="text-muted small">Additive / Multi-Domain Adds</div>
                            </div>
                        </div>
                        <div class="col-md-3">
                            <div class="p-3 bg-light border rounded">
                                <div class="fs-4 fw-bold text-danger">{{ report.conflicts_requiring_review|length }}</div>
                                <div class="text-muted small">Conflicts / Modifications</div>
                            </div>
                        </div>
                    </div>

                    <!-- 1. Conflicts Requiring Decision -->
                    {% if report.conflicts_requiring_review %}
                    <h5 class="fw-bold text-danger">⚠️ Conflicts & Discrepancies (Audited Across All Domain Files)</h5>
                    <div class="table-responsive mb-4">
                        <table class="table table-bordered align-middle">
                            <thead class="table-light">
                                <tr>
                                    <th style="width: 30%;">Term & Associated Files</th>
                                    <th style="width: 45%;">Diff Comparison</th>
                                    <th style="width: 25%;">Resolution Choice</th>
                                </tr>
                            </thead>
                            <tbody>
                                {% for item in report.conflicts_requiring_review %}
                                <tr>
                                    <td>
                                        <strong>{{ item.label }}</strong><br>
                                        <small class="text-muted"><code>{{ item.uri }}</code></small><br>
                                        <div class="mt-2 small text-muted">Currently in:</div>
                                        {% for ef in item.existing_files %}
                                            <span class="badge bg-secondary d-inline-block mt-1">{{ ef }}</span>
                                        {% endfor %}
                                        <div class="mt-2 small text-muted">Files to update:</div>
                                        {% for tf in item.target_files %}
                                            <span class="badge bg-light text-dark border d-inline-block">{{ tf }}</span>
                                        {% endfor %}
                                    </td>
                                    <td>
                                        {% for change in item.changes %}
                                            <div class="mb-2">
                                                <strong>Property:</strong> <code>{{ change.property }}</code>
                                                <span class="badge bg-light text-dark border badge-metric ms-2">{{ change.metric }}</span>
                                                <br>
                                                <div class="diff-old mt-1">Old: {{ change.old }}</div>
                                                <div class="diff-new mt-1">New: {{ change.new }}</div>
                                                <div class="small text-muted mt-1"><em>Suggestion: {{ change.recommendation }}</em></div>
                                            </div>
                                        {% endfor %}
                                    </td>
                                    <td>
                                        <div class="form-check">
                                            <input class="form-check-input" type="radio" name="conflict_{{ loop.index }}" value="overwrite_{{ item.uri }}" id="over_{{ loop.index }}" checked>
                                            <label class="form-check-label small" for="over_{{ loop.index }}">
                                                <strong>Overwrite:</strong> Sync new values to ALL listed files
                                            </label>
                                        </div>
                                        <div class="form-check mt-2">
                                            <input class="form-check-input" type="radio" name="conflict_{{ loop.index }}" value="keep_{{ item.uri }}" id="keep_{{ loop.index }}">
                                            <label class="form-check-label small" for="keep_{{ loop.index }}">
                                                <strong>Keep Existing:</strong> Discard incoming modifications
                                            </label>
                                        </div>
                                    </td>
                                </tr>
                                {% endfor %}
                            </tbody>
                        </table>
                    </div>
                    {% endif %}

                    <!-- Commit Actions -->
                    <div class="d-flex justify-content-end gap-2">
                        <a href="{{ url_for('index') }}" class="btn btn-outline-secondary">Discard Staging</a>
                        <button type="submit" class="btn btn-success px-4">Apply Commits & Rebuild Master</button>
                    </div>
                </form>
            </div>
            {% endif %}
        </div>

        <!-- SHACL REPORT EMBEDDED TAB -->
        <div class="tab-pane fade" id="pills-shacl" role="tabpanel">
            <div class="card p-3">
                <div class="d-flex justify-content-between align-items-center mb-2">
                    <h5 class="fw-bold mb-0">Live SHACL Structural Audit</h5>
                    <a href="reports/shacl" target="_blank" class="btn btn-sm btn-outline-secondary">
                        Open in Fullscreen ↗
                    </a>
                </div>
                <div class="ratio ratio-16x9" style="min-height: 650px;">
                    <iframe src="reports/shacl" style="border: none; border-radius: 8px;"></iframe>
                </div>
            </div>
        </div>
    </div>
</div>

<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
"""

def trigger_master_compile():
    """Triggers the master compilation script."""
    cmd = ["python3", "src/mds_onto_manager.py", "compile"]
    subprocess.run(cmd, check=False)

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE, report=None)

@app.route("/submit-single", methods=["POST"])
def submit_single():
    term_id = request.form["term_id"].strip()
    label = request.form["label"].strip()
    superclass = request.form["superclass"].strip()
    in_domain_raw = request.form.get("in_domain", "").strip()
    definition = request.form["definition"].strip()

    # Parse comma-separated domains
    raw_tokens = [d.strip() for d in in_domain_raw.split(",") if d.strip()]
    if not raw_tokens:
        raw_tokens = ["General"]

    targets = [resolve_domain_target(tok) for tok in raw_tokens]

    temp_g = Graph()
    term_uri = MDS[term_id]
    temp_g.add((term_uri, RDF.type, OWL.Class))
    temp_g.add((term_uri, RDFS.label, Literal(label, lang="en")))
    temp_g.add((term_uri, SKOS.definition, Literal(definition, lang="en")))
    temp_g.add((term_uri, RDFS.subClassOf, URIRef(superclass) if superclass.startswith("http") else MDS[superclass.replace("mds:", "")]))
    for domain_name, _, _ in targets:
        temp_g.add((term_uri, MDS.inDomain, MDSDOM[domain_name]))

    if SHAPES_FILE.exists():
        conforms, _, results_text = pyshacl.validate(temp_g, shacl_graph=str(SHAPES_FILE), inference="rdfs")
        if not conforms:
            flash(f"SHACL Validation Failed:\n{results_text}", "danger")
            return redirect(".")

    # Write to all target domain files
    for domain_name, target_file, exists in targets:
        sub_graph = Graph()
        if target_file.exists():
            sub_graph.parse(target_file, format="turtle")
        else:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            for prefix, ns in STANDARD_PREFIXES.items():
                sub_graph.bind(prefix, ns)

        for triple in temp_g:
            sub_graph.add(triple)
        sub_graph.serialize(destination=str(target_file), format="turtle")

    trigger_master_compile()
    target_names = ", ".join([str(t[1]) for t in targets])
    flash(f"Term '{term_id}' successfully added across [{target_names}] and master ontology recompiled!", "success")
    return redirect(url_for("index"))

@app.route("/upload-bulk", methods=["POST"])
def upload_bulk():
    if "ttl_file" not in request.files:
        flash("No file uploaded.", "danger")
        return redirect(url_for("index"))

    file = request.files["ttl_file"]
    if file.filename == "":
        flash("No file selected.", "danger")
        return redirect(url_for("index"))

    save_path = UPLOAD_FOLDER / file.filename
    file.save(save_path)

    try:
        report = analyze_bulk_file(str(save_path))
    except Exception as e:
        flash(f"Failed to parse Turtle file: {str(e)}", "danger")
        return redirect(url_for("index"))

    return render_template_string(
        HTML_TEMPLATE,
        report=report,
        uploaded_filename=file.filename,
        staged_file_path=str(save_path)
    )

@app.route("/commit-bulk", methods=["POST"])
def commit_bulk():
    file_path = request.form["file_path"]

    resolved_conflicts = {}
    for key, val in request.form.items():
        if key.startswith("conflict_"):
            action, uri = val.split("_", 1)
            resolved_conflicts[uri] = action

    approvals = {
        "approve_all_new": True,
        "approve_all_additive": True,
        "resolved_conflicts": resolved_conflicts
    }

    try:
        stats = commit_bulk_terms(file_path, approvals)
        trigger_master_compile()
        flash(
            f"Bulk Ingestion Committed! Wrote {stats['new_terms_written']} new terms, "
            f"initialized {stats['domains_created']} domains, updated {stats['files_updated']} domain files, "
            f"and resolved {stats['conflicts_resolved']} conflicts.",
            "success"
        )
    except Exception as e:
        flash(f"Commit failed: {str(e)}", "danger")

    return redirect(url_for("index"))

@app.route("/reports/shacl")
def view_shacl_report():
    """Serves the generated SHACL HTML validation report."""
    report_file = REPORTS_DIR / "shacl_report.html"
    if not report_file.exists():
        return """
        <div style="font-family: sans-serif; text-align: center; padding: 50px;">
            <h3 style="color: #6c757d;">No SHACL Report Found</h3>
            <p>Please run <code>./run_pipeline.sh build</code> from the terminal to generate the report.</p>
        </div>
        """, 404
        #flash("No SHACL report found. Please run './run_pipeline.sh build' to generate the report first.", "warning")
        #return redirect(url_for("index"))
    return send_from_directory(str(REPORTS_DIR), "shacl_report.html")

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)