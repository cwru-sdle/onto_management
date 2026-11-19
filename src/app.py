import os
import json
from flask import Flask, request, render_template_string
from rdflib import Graph, Namespace, Literal, RDF, RDFS, OWL, URIRef
from difflib import SequenceMatcher
from pyshacl import validate
from mds_onto_manager import MDSOntologyManager
import os
import sys

# Get the directory where app.py lives (src/) and find its parent (onto_management/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Ensure the 'src/' folder is in the Python path so we can import 'mds_onto_manager'
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Configure paths relative to the Git repository root
MASTER_ONTOLOGY = os.path.join(BASE_DIR, "MDS-Onto.ttl")
DOMAINS_DIR = os.path.join(BASE_DIR, "domains")
SHAPES_FILE = os.path.join(BASE_DIR, "shapes.ttl")

app = Flask(__name__)

# Setup namespaces
MDS = Namespace("https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#")
MDSDOM = Namespace("https://cwrusdle.bitbucket.io/mdsdom/")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")

def get_ontology_hierarchy():
    """
    Parses the ontology to construct a dynamic, nested dictionary of domains:
    { "MajorDomainName": ["SubDomain1", "SubDomain2"] }
    """
    g = Graph()
    if os.path.exists(MASTER_ONTOLOGY):
        g.parse(MASTER_ONTOLOGY, format="turtle")
    else:
        # Fallback default if file is missing initially
        return {"Chemistry": ["EnerMat", "Reactions", "Formulation", "FunctionalGroups"]}

    # Discover all mdsdom: classes
    all_domain_uris = set()
    for s in g.subjects(RDF.type, OWL.Class):
        if str(s).startswith(str(MDSDOM)):
            all_domain_uris.add(s)

    # Map children to parent domains
    hierarchy_map = {}
    children = set()
    temp_relations = []

    for dom_uri in all_domain_uris:
        parent_uris = [p for p in g.objects(dom_uri, RDFS.subClassOf) if str(p).startswith(str(MDSDOM))]
        if parent_uris:
            for parent in parent_uris:
                parent_name = str(parent).split("/")[-1]
                child_name = str(dom_uri).split("/")[-1]
                temp_relations.append((parent_name, child_name))
                children.add(dom_uri)

    # Top-level (major) domains
    top_levels = [str(d).split("/")[-1] for d in all_domain_uris if d not in children]

    # Initialize structure
    for parent in top_levels:
        hierarchy_map[parent] = []

    # Map sub-domains
    for parent, child in temp_relations:
        if parent in hierarchy_map:
            hierarchy_map[parent].append(child)

    # Sort alphabetically
    sorted_hierarchy = {}
    for parent in sorted(hierarchy_map.keys()):
        sorted_hierarchy[parent] = sorted(hierarchy_map[parent])

    return sorted_hierarchy

# Load hierarchy structure for front-end parsing
DOMAIN_HIERARCHY = get_ontology_hierarchy()

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>MDS-Onto Term Submission Pipeline</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">
    <script>
        // Pass Python nested hierarchy dictionary to JavaScript
        const domainHierarchy = {{ hierarchy_json | safe }};

        function updateSubDomains() {
            const majorSelect = document.getElementById("major_domain");
            const subSelect = document.getElementById("sub_domain");
            const selectedMajor = majorSelect.value;

            // Clear previous options
            subSelect.innerHTML = "";

            if (selectedMajor && domainHierarchy[selectedMajor] && domainHierarchy[selectedMajor].length > 0) {
                // Populate sub-domains
                domainHierarchy[selectedMajor].forEach(sub => {
                    let opt = document.createElement("option");
                    opt.value = sub;
                    opt.textContent = sub;
                    subSelect.appendChild(opt);
                });
                subSelect.disabled = false;
            } else {
                // Fallback option for domains with no children (e.g. General, Modeling)
                let opt = document.createElement("option");
                opt.value = selectedMajor;
                opt.textContent = `${selectedMajor} (No Sub-Domains)`;
                subSelect.appendChild(opt);
                subSelect.disabled = true;
            }
        }

        window.onload = function() {
            updateSubDomains();
        };
    </script>
</head>
<body class="bg-light">
    <div class="container py-5">
        <div class="row justify-content-center">
            <div class="col-lg-8">
                <div class="card shadow-lg border-0 rounded-3">
                    <div class="card-header bg-primary text-white py-3">
                        <h3 class="mb-0">⚙️ MDS-Onto Hierarchical Ingestion</h3>
                        <p class="mb-0 opacity-75">Submit new terms to designated named graphs & the master Turtle file</p>
                    </div>
                    <div class="card-body p-4">
                        <form action="/submit" method="post">
                            <div class="row">
                                <div class="col-md-6 mb-3">
                                    <label class="form-label fw-bold">Term ID (PascalCase)</label>
                                    <input type="text" name="term_id" class="form-control" required placeholder="e.g., AliphaticRingCount">
                                </div>
                                <div class="col-md-6 mb-3">
                                    <label class="form-label fw-bold">Human Label</label>
                                    <input type="text" name="label" class="form-control" required placeholder="e.g., Aliphatic Ring Count">
                                </div>
                            </div>

                            <div class="mb-3">
                                <label class="form-label fw-bold">Superclass (e.g., RingCount or cco:ont00001294)</label>
                                <input type="text" name="subclass_of" class="form-control" required placeholder="e.g., RingCount">
                            </div>

                            <div class="mb-3">
                                <label class="form-label fw-bold">SKOS Definition</label>
                                <textarea name="definition" class="form-control" required rows="3" placeholder="Explain this term's meaning within materials data science..."></textarea>
                            </div>

                            <div class="row">
                                <div class="col-md-6 mb-4">
                                    <label class="form-label fw-bold">1. Major Domain Parent</label>
                                    <select id="major_domain" name="major_domain" class="form-select" onchange="updateSubDomains()">
                                        {% for major in domain_list %}
                                        <option value="{{ major }}">{{ major }}</option>
                                        {% endfor %}
                                    </select>
                                </div>
                                <div class="col-md-6 mb-4">
                                    <label class="form-label fw-bold">2. Target Named Graph (Sub-Domain)</label>
                                    <select id="sub_domain" name="sub_domain" class="form-select">
                                        <!-- Dynamic load via JavaScript -->
                                    </select>
                                </div>
                            </div>

                            <div class="d-grid">
                                <button type="submit" class="btn btn-success btn-lg py-2">Add to Hierarchy Pipeline</button>
                            </div>
                        </form>
                    </div>
                </div>
            </div>
        </div>
    </div>
</body>
</html>
"""

@app.route('/')
def index():
    return render_template_string(
        HTML_TEMPLATE, 
        domain_list=sorted(DOMAIN_HIERARCHY.keys()), 
        hierarchy_json=json.dumps(DOMAIN_HIERARCHY)
    )

def validate_candidate_term_in_memory(term_uri, label, superclass_uri, definition, sub_domain_uri):
    """
    Validates a candidate term in-memory before touching any files on disk.
    Returns: (is_valid: bool, error_messages: list[str])
    """
    errors = []

    # 1. Build an in-memory graph of the candidate term
    temp_g = Graph()
    temp_g.bind("mds", MDS)
    temp_g.bind("mdsdom", MDSDOM)
    temp_g.bind("skos", SKOS)

    temp_g.add((term_uri, RDF.type, OWL.Class))
    if label:
        temp_g.add((term_uri, RDFS.label, Literal(label, lang="en")))
    if superclass_uri:
        temp_g.add((term_uri, RDFS.subClassOf, superclass_uri))
    if definition:
        temp_g.add((term_uri, SKOS.definition, Literal(definition, lang="en")))
    temp_g.add((term_uri, MDS.inDomain, sub_domain_uri))

    # 2. Run SHACL Validation against shapes.ttl
    if os.path.exists(SHAPES_FILE):
        shacl_g = Graph().parse(SHAPES_FILE, format="turtle")
        conforms, _, results_text = validate(
            temp_g,
            shacl_graph=shacl_g,
            inference="rdfs"
        )
        if not conforms:
            errors.append(f"SHACL Validation Failed:\n{results_text}")

    # 3. Cross-Domain Definition Conflict Check
    if os.path.exists(DOMAINS_DIR):
        for root, _, files in os.walk(DOMAINS_DIR):
            for file in files:
                if file.endswith(".ttl") and not file.startswith("_"):
                    dom_name = os.path.splitext(file)[0]
                    dom_path = os.path.join(root, file)
                    dom_g = Graph().parse(dom_path, format="turtle")

                    for existing_def in dom_g.objects(term_uri, SKOS.definition):
                        existing_str = str(existing_def).strip()
                        if existing_str:
                            sim = SequenceMatcher(
                                None, existing_str.lower(), definition.lower()
                            ).ratio()
                            if sim < 0.85:
                                errors.append(
                                    f"Cross-Domain Conflict with '{dom_name}.ttl' "
                                    f"(Similarity: {int(sim * 100)}% < 85% threshold).\n"
                                    f"Existing definition in {dom_name}: \"{existing_str}\""
                                )

    return (len(errors) == 0), errors

@app.route('/submit', methods=['POST'])
def submit():
    term_id = request.form['term_id'].strip()
    label = request.form['label'].strip()
    subclass_of = request.form['subclass_of'].strip()
    definition = request.form['definition'].strip()
    major_domain = request.form['major_domain'].strip()
    sub_domain = request.form.get('sub_domain', major_domain).strip()

    new_term_uri = URIRef(f"https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#{term_id}")
    sub_domain_uri = URIRef(f"https://cwrusdle.bitbucket.io/mdsdom/{sub_domain}")

    # Resolve superclass URI
    if ":" in subclass_of:
        prefix, suffix = subclass_of.split(":", 1)
        ns_map = {
            "cco": "https://www.commoncoreontologies.org/",
            "bfo": "http://purl.obolibrary.org/obo/",
            "obo": "http://purl.obolibrary.org/obo/",
            "afe": "http://purl.allotrope.org/ontologies/equipment#",
            "afm": "http://purl.allotrope.org/ontologies/material#",
            "mds": "https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#"
        }
        base_ns = ns_map.get(prefix, "https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#")
        superclass_uri = URIRef(f"{base_ns}{suffix}")
    else:
        superclass_uri = URIRef(f"https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#{subclass_of}")

    # Gatekeeper Step: Validate in memory BEFORE saving
    is_valid, validation_errors = validate_candidate_term_in_memory(
        new_term_uri, label, superclass_uri, definition, sub_domain_uri
    )

    if not is_valid:
        error_items = "".join([f"<li class='list-group-item list-group-item-danger'><pre class='mb-0'>{err}</pre></li>" for err in validation_errors])
        return f"""
        <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">
        <div class="container py-5">
            <div class="card border-danger shadow-sm p-4">
                <h3 class="text-danger">❌ Term Submission Rejected by Pipeline Gatekeeper</h3>
                <p>Your term <strong>mds:{term_id}</strong> did not pass pre-commit validation and was not written to disk:</p>
                <ul class="list-group mb-4">{error_items}</ul>
                <a href="/" class="btn btn-secondary">← Go Back and Fix Term</a>
            </div>
        </div>
        """, 400

    # 1. Update the target Sub-Domain file on disk
    sub_domain_path = os.path.join(DOMAINS_DIR, major_domain, f"{sub_domain}.ttl")
    if major_domain == sub_domain:
        sub_domain_path = os.path.join(DOMAINS_DIR, major_domain, f"{major_domain}_Direct.ttl")

    os.makedirs(os.path.dirname(sub_domain_path), exist_ok=True)
    update_rdf_file(sub_domain_path, new_term_uri, label, superclass_uri, definition, sub_domain_uri)

    # 2. Rebuild the grouped master MDS-Onto.ttl sequentially from all sub-domain Named Graphs
    manager = MDSOntologyManager(master_ttl_path=MASTER_ONTOLOGY, output_dir=DOMAINS_DIR)
    manager.reload_from_subdomain_files_and_rebuild(MASTER_ONTOLOGY)

    return f"""
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">
    <div class="container py-5 text-center">
        <div class="card p-5 shadow-sm border-0 bg-white">
            <h2 class="text-success mb-3">✅ Term Validated & Ingested!</h2>
            <p class="lead"><strong>mds:{term_id}</strong> passed SHACL & Cross-Domain checks and was added to:</p>
            <ul class="list-group list-group-flush mx-auto mb-4" style="max-width: 550px;">
                <li class="list-group-item">📁 Sub-Domain Named Graph: <code>{sub_domain_path}</code></li>
                <li class="list-group-item">🌐 Recompiled Grouped Master: <code>{MASTER_ONTOLOGY}</code></li>
            </ul>
            <p><a href="/" class="btn btn-primary px-4 py-2">Submit Another Term</a></p>
        </div>
    </div>
    """

def update_rdf_file(file_path, term_uri, label, superclass_uri, definition, sub_domain_uri):
    g = Graph()
    if os.path.exists(file_path):
        g.parse(file_path, format="turtle")
    
    # Maintain core ontology namespace binds
    g.bind("mds", MDS)
    g.bind("mdsdom", MDSDOM)
    g.bind("skos", SKOS)

    # Add standard triples
    g.add((term_uri, RDF.type, OWL.Class))
    g.add((term_uri, RDFS.label, Literal(label, lang="en")))
    g.add((term_uri, RDFS.subClassOf, superclass_uri))
    g.add((term_uri, SKOS.definition, Literal(definition, lang="en")))
    g.add((term_uri, MDS.inDomain, sub_domain_uri))

    # Save
    g.serialize(destination=file_path, format="turtle")

if __name__ == '__main__':
    app.run(port=5000, debug=True)


