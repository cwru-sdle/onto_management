#!/usr/bin/env bash
# =============================================================================
# MDS-Onto Automated Build, Audit, SHACL Validation & Reasoning Pipeline
# Place in: onto_management/run_pipeline.sh
# Usage:
#   ./run_pipeline.sh build   (Rebuilds MDS-Onto.ttl from domains/ and validates)
#   ./run_pipeline.sh split   (Splits MDS-Onto.ttl into domains/ and validates)
# =============================================================================

set -euo pipefail

MODE="${1:-build}"
MASTER_FILE="MDS_Onto.ttl"
DOMAINS_DIR="domains"
SHAPES_FILE="shapes.ttl"
REPORT_DIR="reports"

mkdir -p "$REPORT_DIR"

echo "=================================================================="
echo "🚀 Starting MDS-Onto Automated Pipeline (Mode: $MODE)"
echo "=================================================================="

# Step 1: Split or Rebuild Named Graphs
if [[ "$MODE" == "split" ]]; then
    echo "▶ [1/4] Splitting monolithic '$MASTER_FILE' into hierarchical Named Graphs..."
    python3 src/mds_onto_manager.py --action split --master "$MASTER_FILE" --domains-dir "$DOMAINS_DIR"
elif [[ "$MODE" == "build" ]]; then
    echo "▶ [1/4] Compiling sub-domain Named Graphs from '$DOMAINS_DIR/' into grouped '$MASTER_FILE'..."
    python3 src/mds_onto_manager.py --action rebuild --master "$MASTER_FILE" --domains-dir "$DOMAINS_DIR"
else
    echo "❌ Unknown mode: '$MODE'. Use 'build' or 'split'."
    exit 1
fi

# Step 2: Cross-Domain Conflict Audit
echo ""
echo "▶ [2/4] Auditing cross-domain definitions, labels, and superclasses..."
python3 src/check_domain_conflicts.py \
    --mode domains \
    --path "$DOMAINS_DIR" \
    --threshold 0.85 \
    --export "$REPORT_DIR/ontology_conflicts.json" \
    --fail-on-severe

# Step 3 & 4: SHACL Validation & OWL Reasoning (HermiT)
echo ""
echo "▶ [3/4 & 4/4] Running SHACL validation and HermiT OWL Reasoner on '$MASTER_FILE'..."
python3 - <<EOF
import sys
from rdflib import Graph
from pyshacl import validate
from owlready2 import get_ontology, sync_reasoner_hermit

master_path = "${MASTER_FILE}"
shapes_path = "${SHAPES_FILE}"

print("  • Running pySHACL against", shapes_path)
data_g = Graph().parse(master_path, format="turtle")
shacl_g = Graph().parse(shapes_path, format="turtle")

conforms, results_graph, results_text = validate(
    data_g,
    shacl_graph=shacl_g,
    inference="rdfs"
)

if not conforms:
    print("❌ SHACL Validation Failed:")
    print(results_text)
    sys.exit(1)
print("  ✅ SHACL Validation Passed!")

print("  • Running HermiT OWL Reasoner via owlready2...")
# Convert Turtle to temporary RDF/XML for owlready2 compatibility
tmp_xml = "${REPORT_DIR}/_tmp_reasoning.owl"
data_g.serialize(destination=tmp_xml, format="xml")

try:
    onto = get_ontology(f"file://{tmp_xml}").load()
    with onto:
        sync_reasoner_hermit(infer_property_values=True)
    inconsistent_classes = list(onto.inconsistent_classes())
    if inconsistent_classes:
        print(f"❌ Unsatisfiable classes found: {inconsistent_classes}")
        sys.exit(1)
    print("  ✅ HermiT Reasoner Passed! Ontology is logically consistent.")
except Exception as e:
    print(f"❌ Reasoner Error / Logical Inconsistency: {e}")
    sys.exit(1)
EOF

echo ""
echo "=================================================================="
echo "🎉 Pipeline Succeeded! '$MASTER_FILE' is built, grouped, and valid."
echo "=================================================================="
