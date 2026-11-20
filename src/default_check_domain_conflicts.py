"""
src/check_domain_conflicts.py
Audits MDS-Onto domains/ directory for cross-domain semantic conflicts.
Recognizes legitimate multi-domain terms while catching desynchronized definitions.
"""

import sys
from pathlib import Path
from difflib import SequenceMatcher
from typing import Dict, List, Any
from rdflib import Graph, RDF, RDFS, OWL, URIRef
from rdflib.namespace import SKOS

DOMAINS_DIR = Path("domains")

def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, (a or "").strip(), (b or "").strip()).ratio()

def audit_domain_conflicts():
    print(f"Scanning all sub-domain graphs in {DOMAINS_DIR} for conflicts...")
    ttl_files = [f for f in DOMAINS_DIR.rglob("*.ttl") if not f.name.startswith("_")]
    if not ttl_files:
        print("No .ttl domain files found.")
        sys.exit(0)

    term_occurrences: Dict[URIRef, List[Dict[str, Any]]] = {}

    for ttl_path in ttl_files:
        g = Graph()
        try:
            g.parse(ttl_path, format="turtle")
        except Exception as e:
            print(f"Warning: Failed to parse {ttl_path}: {e}")
            continue

        for s in set(g.subjects(RDF.type, OWL.Class)):
            label = str(g.value(s, RDFS.label) or "")
            definition = str(g.value(s, SKOS.definition) or "")
            superclass = g.value(s, RDFS.subClassOf)

            if s not in term_occurrences:
                term_occurrences[s] = []

            term_occurrences[s].append({
                "file": str(ttl_path),
                "label": label,
                "definition": definition,
                "superclass": str(superclass) if superclass else None
            })

    conflicts = []
    legitimate_multi_domain = 0

    for uri, instances in term_occurrences.items():
        if len(instances) <= 1:
            continue

        first = instances[0]
        has_conflict = False
        mismatches = []

        for other in instances[1:]:
            sim = similarity(first["definition"], other["definition"])
            if first["definition"] != other["definition"]:
                mismatches.append(f"Definition mismatch between {first['file']} and {other['file']} (Similarity: {sim:.1%})")
                has_conflict = True

            if first["label"] and other["label"] and first["label"].strip() != other["label"].strip():
                mismatches.append(f"Label mismatch ('{first['label']}' vs '{other['label']}') between {first['file']} and {other['file']}")
                has_conflict = True

            if first["superclass"] != other["superclass"]:
                mismatches.append(f"Superclass mismatch ({first['superclass']} vs {other['superclass']}) between {first['file']} and {other['file']}")
                has_conflict = True

        if has_conflict:
            conflicts.append({
                "uri": str(uri),
                "instances": instances,
                "mismatches": mismatches
            })
        else:
            legitimate_multi_domain += 1

    print("\n" + "="*70)
    print("MDS-ONTO CONFLICT AUDIT REPORT")
    print("="*70)
    print(f"Total Unique Classes Audited: {len(term_occurrences)}")
    print(f"Legitimate Multi-Domain Terms (Synchronized): {legitimate_multi_domain}")
    print(f"Semantic/Structural Conflicts Detected: {len(conflicts)}")

    if conflicts:
        print("\nCRITICAL CONFLICTS REQUIRING ATTENTION:")
        for c in conflicts:
            print(f"\n[CONFLICT] URI: {c['uri']}")
            print(f"  Files involved: {[inst['file'] for inst in c['instances']]}")
            for m in c['mismatches']:
                print(f"   -> {m}")
        print("\nAudit Failed: Please resolve desynchronized domain definitions.")
        sys.exit(1)
    else:
        print("\nSuccess: No conflicts detected across domain files.")
        sys.exit(0)

if __name__ == "__main__":
    audit_domain_conflicts()
