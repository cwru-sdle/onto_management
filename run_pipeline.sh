#!/usr/bin/env bash
# ==============================================================================
# run_pipeline.sh - Master MDS_Onto Build, Audit & Validation Automation Script
# ==============================================================================
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

if [[ -z "${VIRTUAL_ENV:-}" ]]; then
    if [[ -d ".venv" ]]; then
        echo -e "${BLUE}Activating virtual environment (.venv)...${NC}"
        source .venv/bin/activate
    else
        echo -e "${RED}Error: Virtual environment not found. Run 'python3 -m venv .venv && pip install -r requirements.txt' first.${NC}"
        exit 1
    fi
fi

print_usage() {
    echo -e "${YELLOW}Usage:${NC} ./run_pipeline.sh [command]"
    echo ""
    echo "Commands:"
    echo "  build                 Audit domain conflicts, recompile MDS_Onto.ttl, run SHACL & HermiT reasoner"
    echo "  audit                 Audit all sub-domain files in domains/ for desynchronized definitions"
    echo "  split                 Split master MDS_Onto.ttl into domains/<Domain>/<Domain>.ttl by mds:inDomain"
    echo "  ingest <file.ttl>     Perform a CLI pre-ingestion audit on a Turtle file"
    echo "  serve                 Start the Flask Ingestion & Staging Web Portal"
    echo "  clean                 Remove temporary upload files and Python cache"
    echo ""
}

cmd_audit() {
    echo -e "\n${BLUE}====================================================================${NC}"
    echo -e "${BLUE}Step 1: Auditing Cross-Domain Semantic Conflicts & Multi-Domain Sync${NC}"
    echo -e "${BLUE}====================================================================${NC}"
    python3 src/check_domain_conflicts.py
    echo -e "${GREEN}✓ Domain audit passed with zero desynchronized definitions.${NC}\n"
}

cmd_build() {
    echo -e "\n${BLUE}Starting MDS_Onto Pipeline Build Process...${NC}"

    cmd_audit

    echo -e "${BLUE}====================================================================${NC}"
    echo -e "${BLUE}Step 2: Recompiling Master MDS_Onto.ttl from domains/ Named Graphs  ${NC}"
    echo -e "${BLUE}====================================================================${NC}"
    python3 src/mds_onto_manager.py compile
    echo -e "${GREEN}✓ Master MDS_Onto.ttl successfully generated.${NC}\n"

    echo -e "${BLUE}====================================================================${NC}"
    echo -e "${BLUE}Step 3: Running Global SHACL Validation (shapes.ttl)                ${NC}"
    echo -e "${BLUE}====================================================================${NC}"
    if [[ -f "shapes.ttl" ]]; then
        # -f json-ld serializes the report as JSON-LD
        # -o writes the output directly to the specified file path
        pyshacl -s shapes.ttl -m -f json-ld -o reports/shacl_report.json MDS_Onto.ttl
        # pyshacl -s shapes.ttl -m -f table MDS_Onto.ttl
        echo -e "${GREEN}✓ SHACL validation conforms to all shape rules.${NC}\n"
    else
        echo -e "${YELLOW}Notice: shapes.ttl not found. Skipping SHACL validation.${NC}\n"
    fi

    echo -e "${BLUE}====================================================================${NC}"
    echo -e "${BLUE}Step 4: Executing HermiT Reasoner (Logical Consistency Check)       ${NC}"
    echo -e "${BLUE}====================================================================${NC}"
    python3 - << 'EOF'
import sys
from owlready2 import get_ontology, sync_reasoner_hermit, Nothing

onto = get_ontology("MDS_Onto.ttl").load()
print("Invoking HermiT reasoner...")
with onto:
    sync_reasoner_hermit(infer_property_values=True)

unsatisfiable = list(Nothing.instances())
if unsatisfiable:
    print(f"\033[0;31mError: Unsatisfiable classes detected by HermiT reasoner: {unsatisfiable}\033[0m")
    sys.exit(1)
else:
    print("\033[0;32m✓ HermiT reasoning complete: Ontology is logically consistent with 0 unsatisfiable classes.\033[0m")
EOF

    echo -e "\n${GREEN}====================================================================${NC}"
    echo -e "${GREEN}MDS_Onto Build Succeeded: Master Artifact is Valid & Ready for Git! ${NC}"
    echo -e "${GREEN}====================================================================${NC}\n"
}

cmd_split() {
    echo -e "\n${BLUE}Splitting master MDS_Onto.ttl into modular domains/ files...${NC}"
    python3 src/mds_onto_manager.py split
    echo -e "${GREEN}✓ Modular splitting completed.${NC}\n"
}

cmd_ingest() {
    local target_file="${1:-}"
    if [[ -z "$target_file" ]]; then
        echo -e "${RED}Error: Please specify a Turtle file to ingest/audit. Example: ./run_pipeline.sh ingest incoming.ttl${NC}"
        exit 1
    fi
    python3 src/bulk_ingest.py "$target_file" --audit
}

cmd_serve() {
    echo -e "${BLUE}Starting MDS_Onto Ingestion & Staging Web Application...${NC}"
    python3 src/app.py
}

cmd_clean() {
    echo -e "${YELLOW}Cleaning uploads and Python cache...${NC}"
    rm -rf uploads/*
    find . -type d -name "__pycache__" -exec rm -rf {} +
    echo -e "${GREEN}✓ Workspace clean.${NC}"
}

COMMAND="${1:-build}"
case "$COMMAND" in
    build)
        cmd_build
        ;;
    audit)
        cmd_audit
        ;;
    split)
        cmd_split
        ;;
    ingest)
        shift
        cmd_ingest "${1:-}"
        ;;
    serve)
        cmd_serve
        ;;
    clean)
        cmd_clean
        ;;
    *)
        print_usage
        exit 1
        ;;
esac
