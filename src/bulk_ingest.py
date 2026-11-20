"""
src/bulk_ingest.py
MDS-Onto Bulk Ingestion, Semantic Diffing, and Multi-Domain Routing Engine.
Supports cross-domain conflict auditing and multi-domain term propagation.
"""

import sys
import os
import re
import argparse
from pathlib import Path
from difflib import SequenceMatcher
from typing import Any
from rdflib import Graph, Namespace, RDF, RDFS, OWL, URIRef, Literal
from rdflib.namespace import SKOS


DOMAINS_DIR = Path("domains")

CORE_NAMESPACES = {
    "afe": "http://purl.allotrope.org/ontologies/equipment#",
    "afm": "http://purl.allotrope.org/ontologies/material#",
    "afr": "http://purl.allotrope.org/ontologies/result#",
    "bfo": "http://purl.obolibrary.org/obo/",
    "cco": "https://www.commoncoreontologies.org/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcat": "http://www.w3.org/ns/dcat#",
    "dcmi": "http://purl.org/dc/terms/",
    "dcterms": "http://purl.org/dc/terms/",
    "envo": "http://purl.obolibrary.org/obo/envo/releases/2026-06-26/envo.owl",
    "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "geosparql": "http://www.opengis.net/ont/geosparql#",
    "goo": "https://ucf-henat.github.io/GeoOutageOnto/#",
    "lpbfo": "https://www.emi.fraunhofer.de/ontologies/LPBFO#",
    "mds": "https://cwrusdle.bitbucket.io/files/MDS_Onto/index-en.html#",
    "mdsdom": "https://cwrusdle.bitbucket.io/mdsdom/",
    "ncit": "http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#",
    "obo": "http://purl.obolibrary.org/obo/",
    "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "pbfa": "https://w3id.org/ODE_AM/PBFAO/",
    "prov": "http://www.w3.org/ns/prov#",
    "qudt": "http://qudt.org/schema/qudt/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "ro": "http://purl.obolibrary.org/obo/ro.owl#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "unit": "http://qudt.org/vocab/unit/",
    "xsd": "http://www.w3.org/2001/XMLSchema#"
}

MDS = Namespace(CORE_NAMESPACES["mds"])
MDSDOM = Namespace(CORE_NAMESPACES["mdsdom"])

STANDARD_PREFIXES = {
    "mds": MDS,
    "mdsdom": MDSDOM,
    "owl": OWL,
    "rdfs": RDFS,
    "skos": SKOS,
    "rdf": RDF
}

def similarity(a: str, b: str) -> float:
    """Computes string similarity ratio between 0.0 and 1.0."""
    return SequenceMatcher(None, (a or "").strip(), (b or "").strip()).ratio()

def to_pascal_case(name: str) -> str:
    """
    Converts a string or URI fragment into clean PascalCase.
    Examples:
      'ener_mat' -> 'EnerMat'
      'EnerMat'  -> 'EnerMat'
      'xrd-diffraction' -> 'XrdDiffraction'
    """
    if not name:
        return "General"
    if "#" in name:
        name = name.split("#")[-1]
    elif "/" in name:
        name = name.split("/")[-1]
    elif ":" in name:
        name = name.split(":")[-1]

    words = re.split(r'[^a-zA-Z0-9]+', name)
    words = [w for w in words if w]
    if not words:
        return "General"

    return "".join(w[0].upper() + w[1:] for w in words)

def scan_domain_catalog() -> dict[str, Path]:
    """
    Scans the domains/ directory and builds a lookup table mapping
    lowercase domain/sub-domain names to their actual file paths.
    """
    catalog: dict[str, Path] = {}
    if not DOMAINS_DIR.exists():
        return catalog

    for ttl_path in DOMAINS_DIR.rglob("*.ttl"):
        if ttl_path.name.startswith("_"):
            continue
        sub_name = ttl_path.stem.lower().replace("_direct", "")
        parent_dir = ttl_path.parent.name.lower() 
        #sub_name = ttl_path.stem.lower()
        #parent_dir = ttl_path.parent.name.lower()

        catalog[sub_name] = ttl_path
        if parent_dir != "domains" and parent_dir not in catalog:
            catalog[parent_dir] = ttl_path

    return catalog

def resolve_domain_target(domain_raw: str) -> tuple[str, Path, bool]:
    """
    Resolves a single domain target:
    1. If no domain is provided -> routes to domains/General/General.ttl
    2. Converts domain to PascalCase
    3. Checks if it matches an existing file or directory in domains/
    4. If found -> returns (PascalName, existing_file_path, exists=True)
    5. If not found -> returns (PascalName, new_file_path, exists=False)
    """
    if not domain_raw or str(domain_raw).strip() == "":
        pascal_name = "General"
        target_path = DOMAINS_DIR / "General" / "General.ttl"
        return pascal_name, target_path, target_path.exists()

    pascal_name = to_pascal_case(str(domain_raw))
    catalog = scan_domain_catalog()
    lower_target = pascal_name.lower()

    if lower_target in catalog:
        return pascal_name, catalog[lower_target], True
    else:
        target_path = DOMAINS_DIR / pascal_name / f"{pascal_name}.ttl"
        return pascal_name, target_path, False

def load_existing_domain_index() -> dict[URIRef, dict[str, Any]]:
    """
    Scans ALL sub-domain files across every folder in domains/.
    Maps every existing term URI to:
      - 'files': list of all Path objects where this term is currently defined
      - 'graph': merged Graph containing all triples asserted across all domain files
    """
    index: dict[URIRef, dict[str, Any]] = {}
    if not DOMAINS_DIR.exists():
        return index

    for ttl_path in DOMAINS_DIR.rglob("*.ttl"):
        g = Graph()
        try:
            g.parse(ttl_path, format="turtle")
        except Exception:
            continue

        for subject in set(g.subjects(RDF.type, OWL.Class)):
            if str(subject).startswith(str(MDSDOM)):
                continue
            if subject not in index:
                index[subject] = {"files": [], "graph": Graph()}
            if ttl_path not in index[subject]["files"]:
                index[subject]["files"].append(ttl_path)
            for p, o in g.predicate_objects(subject):
                index[subject]["graph"].add((subject, p, o))

    return index

def analyze_bulk_file(file_path: str) -> dict[str, Any]:
    """
    Analyzes an uploaded Turtle file against all existing domain files.
    Handles single-domain and multi-domain terms.
    """
    incoming_g = Graph()
    incoming_g.parse(file_path, format="turtle")

    existing_index = load_existing_domain_index()

    report: dict[str, list[Any]] = {
        "new_terms_existing_domain": [],
        "new_terms_new_domain": [],
        "safe_additions": [],
        "conflicts_requiring_review": [],
        "no_op_terms": []
    }

    subjects = set(incoming_g.subjects(RDF.type, OWL.Class))

    for s in subjects:
        if str(s).startswith(str(MDSDOM)):
            continue

        domain_objs = list(incoming_g.objects(s, MDS.inDomain))
        targets: list[tuple[str, Path, bool]] = []

        if not domain_objs:
            targets.append(resolve_domain_target(None))
        else:
            for d in domain_objs:
                targets.append(resolve_domain_target(str(d)))

        target_files = [str(t[1]) for t in targets]
        domain_names = [t[0] for t in targets]
        has_new_domain = any(not t[2] for t in targets)

        label = str(incoming_g.value(s, RDFS.label) or s.split("/")[-1].split("#")[-1])
        definition = str(incoming_g.value(s, SKOS.definition) or "")
        parent = incoming_g.value(s, RDFS.subClassOf)

        if s not in existing_index:
            term_entry = {
                "uri": str(s),
                "label": label,
                "definition": definition,
                "parent": str(parent) if parent else "mds:Term",
                "domains": domain_names,
                "target_files": target_files,
                "has_domain_tag": bool(domain_objs)
            }
            if has_new_domain:
                report["new_terms_new_domain"].append(term_entry)
            else:
                report["new_terms_existing_domain"].append(term_entry)
            continue

        old_g = existing_index[s]["graph"]
        old_def = str(old_g.value(s, SKOS.definition) or "")
        old_label = str(old_g.value(s, RDFS.label) or "")
        old_parent = old_g.value(s, RDFS.subClassOf)
        existing_files = [str(f) for f in existing_index[s]["files"]]

        diffs = []

        if definition and old_def and definition.strip() != old_def.strip():
            sim_ratio = similarity(old_def, definition)
            diffs.append({
                "property": "skos:definition",
                "old": old_def,
                "new": definition,
                "metric": f"{sim_ratio:.1%}",
                "recommendation": "Auto-Merge (Typo/Formatting)" if sim_ratio >= 0.85 else "Manual Review (Semantic Shift)"
            })

        if parent and old_parent and parent != old_parent:
            diffs.append({
                "property": "rdfs:subClassOf",
                "old": str(old_parent),
                "new": str(parent),
                "metric": "Structural",
                "recommendation": "Manual Review (Superclass Change)"
            })

        if label and old_label and label.strip() != old_label.strip():
            diffs.append({
                "property": "rdfs:label",
                "old": old_label,
                "new": label,
                "metric": "Label Mismatch",
                "recommendation": "Manual Review (Label Replaced)"
            })

        if diffs:
            report["conflicts_requiring_review"].append({
                "uri": str(s),
                "label": label or old_label,
                "existing_files": existing_files,
                "target_files": list(set(existing_files + target_files)),
                "changes": diffs
            })
        else:
            old_pos = set(old_g.predicate_objects(s))
            new_pos = set(incoming_g.predicate_objects(s))
            additive = new_pos - old_pos
            newly_added_files = [f for f in target_files if f not in existing_files]

            if additive or newly_added_files:
                report["safe_additions"].append({
                    "uri": str(s),
                    "label": label or old_label,
                    "existing_files": existing_files,
                    "target_files": list(set(existing_files + target_files)),
                    "newly_added_domains": newly_added_files,
                    "added_properties_count": len(additive),
                    "properties": [str(p.split("/")[-1].split("#")[-1]) for p, _ in additive]
                })
            else:
                report["no_op_terms"].append(str(s))

    return report

def commit_bulk_terms(upload_path: str, approvals: dict[str, Any]) -> dict[str, int]:
    """
    Applies validated additions and approved conflict merges.
    Updates ALL target and existing domain files for multi-domain terms.
    """
    incoming_g = Graph()
    incoming_g.parse(upload_path, format="turtle")
    existing_index = load_existing_domain_index()

    stats = {
        "new_terms_written": 0,
        "domains_created": 0,
        "files_updated": 0,
        "conflicts_resolved": 0
    }

    file_updates: dict[Path, Graph] = {}

    def get_file_graph(target_path: Path) -> Graph:
        if target_path not in file_updates:
            file_updates[target_path] = Graph()
            if target_path.exists():
                file_updates[target_path].parse(target_path, format="turtle")
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                for prefix, ns in STANDARD_PREFIXES.items():
                    file_updates[target_path].bind(prefix, ns)
                stats["domains_created"] += 1
        return file_updates[target_path]

    for s in set(incoming_g.subjects(RDF.type, OWL.Class)):
        if str(s).startswith(str(MDSDOM)):
            continue
        s_str = str(s)
        domain_objs = list(incoming_g.objects(s, MDS.inDomain))
        targets: list[Path] = []

        if not domain_objs:
            _, p, _ = resolve_domain_target(None)
            targets.append(p)
        else:
            for d in domain_objs:
                _, p, _ = resolve_domain_target(str(d))
                targets.append(p)

        should_write = False
        action = "keep"

        if s not in existing_index:
            if approvals.get("approve_all_new", True):
                should_write = True
                stats["new_terms_written"] += 1
                destination_paths = set(targets)
        else:
            destination_paths = set(existing_index[s]["files"] + targets)
            if approvals.get("approve_all_additive", True) and s_str in approvals.get("additive_uris", []):
                should_write = True
            elif s_str in approvals.get("resolved_conflicts", {}):
                action = approvals["resolved_conflicts"][s_str]
                if action == "overwrite":
                    should_write = True
                    stats["conflicts_resolved"] += 1

        if should_write:
            incoming_triples = list(incoming_g.predicate_objects(s))
            for dest in destination_paths:
                fg = get_file_graph(dest)
                if action == "overwrite":
                    for p, _ in incoming_triples:
                        if p in [SKOS.definition, RDFS.label, RDFS.subClassOf]:
                            fg.remove((s, p, None))

                for p, o in incoming_triples:
                    fg.add((s, p, o))

    for target_path, graph in file_updates.items():
        graph.serialize(destination=str(target_path), format="turtle")
        stats["files_updated"] += 1

    return stats

def cli_audit_file(file_path: str):
    """Command-line audit display for headless runs in run_pipeline.sh."""
    print(f"Auditing incoming bulk file: {file_path}")
    if not os.path.exists(file_path):
        print(f"Error: File {file_path} not found.")
        sys.exit(1)

    report = analyze_bulk_file(file_path)
    print("\n" + "="*70)
    print(f"BULK INGESTION AUDIT: {file_path}")
    print("="*70)
    print(f"New terms in existing domains: {len(report['new_terms_existing_domain'])}")
    print(f"New terms in new domains:      {len(report['new_terms_new_domain'])}")
    print(f"Additive / Multi-domain adds:  {len(report['safe_additions'])}")
    print(f"Conflicts requiring review:    {len(report['conflicts_requiring_review'])}")
    print(f"Identical (No-Op) terms:       {len(report['no_op_terms'])}")

    if report["conflicts_requiring_review"]:
        print("\nCRITICAL CONFLICTS DETECTED:")
        for c in report["conflicts_requiring_review"]:
            print(f"  - Term: {c['label']} ({c['uri']})")
            for diff in c["changes"]:
                print(f"    * {diff['property']}: old='{diff['old']}' vs new='{diff['new']}' ({diff['recommendation']})")
        print("\nNotice: Use the web application or approve resolutions to merge conflicting files.")
        sys.exit(2)
    else:
        print("\nAudit Passed: File contains only safe new terms and additive triples.")
        sys.exit(0)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MDS-Onto Bulk TTL Ingestion Engine")
    parser.add_argument("file", nargs="?", help="Path to Turtle (.ttl) file to audit/ingest")
    parser.add_argument("--audit", action="store_true", help="Perform non-destructive CLI audit")
    args = parser.parse_args()

    if args.file:
        cli_audit_file(args.file)
    else:
        print("Usage: python3 src/bulk_ingest.py <file.ttl> --audit")
        sys.exit(1)