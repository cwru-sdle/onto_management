#!/usr/bin/env python3
"""
src/check_domain_conflicts.py
Audits MDS-Onto domains/ directory for cross-domain semantic conflicts.
Recognizes legitimate multi-domain terms while catching desynchronized definitions.
MDS_Onto Cross-Domain Conflict Checker
Identifies divergent definitions, labels, and class hierarchies across domains.
"""

import os
from pathlib import Path
import re
import json
import argparse
from difflib import SequenceMatcher
from collections import defaultdict
from rdflib import SKOS, Graph, Namespace, URIRef, Literal, RDF, RDFS, OWL

# 1. Authoritative MDS_Onto namespaces only (no rdflib built-in clutter)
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
    "foaf": "http://xmlns.com/foaf/0.1/",
    "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#",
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

DOMAINS_DIR = Path("domains")


def clean_text(text: str) -> str:
    """Normalizes whitespace, quotes, and punctuation for fair text comparison."""
    if not text:
        return ""
    text = re.sub(r"\s+", " ", str(text).strip())
    # Strip enclosing quotes or trailing punctuation variations
    text = text.strip('"\' ')
    return text


def similarity_ratio(a: str, b: str) -> float:
    """Computes Levenshtein-based similarity ratio between two strings [0.0 - 1.0]."""
    return SequenceMatcher(None, clean_text(a).lower(), clean_text(b).lower()).ratio()


class OntologyConflictAuditor:
    def __init__(self, similarity_threshold: float = 0.85):
        self.similarity_threshold = similarity_threshold
        self.term_index = defaultdict(lambda: {
            "domains": set(),
            "definitions": defaultdict(set),
            "parents": defaultdict(set),
            "labels": defaultdict(set)
        })

    def scan_domain_folder(self, domains_dir: str = "domains"):
        """Scans individual domain .ttl files to track domain-specific provenance."""
        print(f"🔍 Scanning domain directory: '{domains_dir}'...")
        ttl_count = 0

        for root, _, files in os.walk(domains_dir):
            for file in files:
                if file.endswith(".ttl") and not file.startswith("_"):  # Skip composite files
                    domain_name = os.path.splitext(file)[0]
                    file_path = os.path.join(root, file)
                    ttl_count += 1
                    self._parse_file(file_path, domain_name)

        print(f" Loaded {ttl_count} domain files into memory.\n")

    def scan_master_file(self, master_ttl_path: str = "MDS_Onto.ttl"):
        """Scans a single monolithic MDS_Onto.ttl graph using mds:inDomain annotations."""
        print(f"🔍 Scanning master ontology: '{master_ttl_path}'...")
        g = Graph()
        g.parse(master_ttl_path, format="turtle")

        for term in set(g.subjects()):
            if isinstance(term, URIRef):
                # Discover domains associated with this term
                domains = list(g.objects(term, MDS.inDomain))
                domain_names = [str(d).split("/")[-1].split("#")[-1] for d in domains] or ["Unspecified"]

                # Extract annotations
                defs = {clean_text(str(o)) for o in g.objects(term, SKOS.definition)}
                labels = {clean_text(str(o)) for o in g.objects(term, RDFS.label)}
                parents = {str(o).split("/")[-1].split("#")[-1] for o in g.objects(term, RDFS.subClassOf) if isinstance(o, URIRef)}

                for dom in domain_names:
                    self.term_index[term]["domains"].add(dom)
                    for d in defs:
                        self.term_index[term]["definitions"][dom].add(d)
                    for lbl in labels:
                        self.term_index[term]["labels"][dom].add(lbl)
                    for p in parents:
                        self.term_index[term]["parents"][dom].add(p)

    def _parse_file(self, file_path: str, domain_name: str):
        g = Graph()
        try:
            g.parse(file_path, format="turtle")
        except Exception as e:
            print(f"⚠️ Warning: Could not parse {file_path}: {e}")
            return

        for term in set(g.subjects(RDF.type, OWL.Class)):
            if not isinstance(term, URIRef):
                continue

            self.term_index[term]["domains"].add(domain_name)

            # Definitions
            for d in g.objects(term, SKOS.definition):
                self.term_index[term]["definitions"][domain_name].add(clean_text(str(d)))

            # Labels
            for lbl in g.objects(term, RDFS.label):
                self.term_index[term]["labels"][domain_name].add(clean_text(str(lbl)))

            # Superclasses
            for parent in g.objects(term, RDFS.subClassOf):
                if isinstance(parent, URIRef):
                    p_name = str(parent).split("/")[-1].split("#")[-1]
                    self.term_index[term]["parents"][domain_name].add(p_name)

    def find_conflicts(self):
        """Analyzes indexed terms for cross-domain definition and structural divergence."""
        definition_conflicts = []
        superclass_conflicts = []
        label_conflicts = []

        for term_uri, data in self.term_index.items():
            short_id = str(term_uri).split("/")[-1].split("#")[-1]
            domains = sorted(list(data["domains"]))

            # Only check terms present in multiple domains (or with multiple distinct definitions)
            all_definitions_by_domain = []
            for dom, defs in data["definitions"].items():
                for d in defs:
                    if d:  # Ignore empty definitions
                        all_definitions_by_domain.append((dom, d))

            # 1. Check for conflicting definitions
            if len(all_definitions_by_domain) > 1:
                # Pairwise comparison
                for i in range(len(all_definitions_by_domain)):
                    for j in range(i + 1, len(all_definitions_by_domain)):
                        dom_a, def_a = all_definitions_by_domain[i]
                        dom_b, def_b = all_definitions_by_domain[j]

                        # If text differs
                        if def_a.lower() != def_b.lower():
                            sim = similarity_ratio(def_a, def_b)
                            if sim < self.similarity_threshold:
                                definition_conflicts.append({
                                    "term_id": short_id,
                                    "uri": str(term_uri),
                                    "domain_a": dom_a,
                                    "definition_a": def_a,
                                    "domain_b": dom_b,
                                    "definition_b": def_b,
                                    "similarity": round(sim, 3),
                                    "conflict_level": "SEVERE" if sim < 0.40 else "MODERATE"
                                })

            # 2. Check for differing parent superclasses across domains
            all_parents_by_domain = defaultdict(set)
            for dom, parents in data["parents"].items():
                all_parents_by_domain[dom].update(parents)

            distinct_parent_sets = set(frozenset(p) for p in all_parents_by_domain.values() if p)
            if len(distinct_parent_sets) > 1:
                superclass_conflicts.append({
                    "term_id": short_id,
                    "uri": str(term_uri),
                    "hierarchies": {d: sorted(list(p)) for d, p in all_parents_by_domain.items() if p}
                })

            # 3. Check for differing human labels
            distinct_labels = set()
            for dom, lbls in data["labels"].items():
                distinct_labels.update(lbls)
            if len(distinct_labels) > 1:
                label_conflicts.append({
                    "term_id": short_id,
                    "labels": sorted(list(distinct_labels)),
                    "domains": domains
                })

        return definition_conflicts, superclass_conflicts, label_conflicts

            # Only check terms present in multiple domains (or with multiple distinct definitions)
            #def_to_domains = defaultdict(list)
            #for dom, defs in data["definitions"].items():
            #    for d in defs:
            #        if d:
            #            def_to_domains[clean_text(d)].append(dom)
            #if len(def_to_domains) > 1:
            #    distinct_defs = list(def_to_domains.keys())
            #    has_severe = False
            #    pairwise_sims = []

                # Compute pairwise similarities to determine the highest
            #    for i in range(len(distinct_defs)):
            #        for j in range(i + 1, len(distinct_defs)):
            #            sim = similarity_ratio(distinct_defs[i], distinct_defs[j])
            #            pairwise_sims.append(sim)
            #            if sim < 0.40: 
            #                has_severe = True
                
                # check if any pairwise similarity falls below the flag
            #    min_sim = min(pairwise_sims) if pairwise_sims else 1.0
            #    if min_sim < self.similarity_threshold:
            #        definition_conflicts.append({
            #            "term_id": short_id,
            #            "uri": str(term_uri),
            #            "definitions": [
            #                {"text": def_text, "domains": sorted(doms)}
            #                for def_text, doms in def_to_domains.items()
            #            ],
            #            "min_similarity": round(min_sim, 3),
            #            "conflict_level": "SEVERE" if has_severe else "MODERATE"
            #        })
            
            # 2. Check for differing parent superclasses across domains
            #all_parents_by_domain = defaultdict(set)
            #for dom, parents in data["parents"].items():
            #    all_parents_by_domain[dom].update(parents)

            #distinct_parent_sets = set(frozenset(p) for p in all_parents_by_domain.values() if p)
            #if len(distinct_parent_sets) > 1:
            #    superclass_conflicts.append({
            #        "term_id": short_id,
            #        "uri": str(term_uri),
            #        "hierarchies": {d: sorted(list(p)) for d, p in all_parents_by_domain.items() if p}
            #    })

            # 3. Check for differing human labels
            #label_to_domains = defaultdict(list)
            #for dom, lbls in data["labels"].items():
            #    for lbl in lbls:
            #        if lbl:
            #            label_to_domains[clean_text(lbl)].append(dom)
            
            #if len(label_to_domains) > 1:
            #    label_conflicts.append({
            #        "term_id": short_id,
            #        "uri": str(term_uri),
            #        "labels": [
            #            {"text": lbl_text, "domains": sorted(doms)}
            #            for lbl_text, doms in label_to_domains.items()
            #        ],
            #        "all_domains": domains
            #    })

        #return definition_conflicts, superclass_conflicts, label_conflicts

    def generate_report(self, def_conflicts, super_conflicts, lbl_conflicts, export_json=None):
        """Prints a human-readable CLI report and optionally exports JSON."""
        print("=================================================================")
        print("          MDS_ONTO CROSS-DOMAIN CONFLICT AUDIT REPORT            ")
        print("=================================================================\n")

        print(f"📊 Summary Statistics:")
        print(f"   • Total Unique Terms Analyzed: {len(self.term_index)}")
        print(f"   • Cross-Domain Definition Conflicts: {len(def_conflicts)}")
        print(f"   • Superclass Hierarchy Mismatches:  {len(super_conflicts)}")
        print(f"   • Label Discrepancies:             {len(lbl_conflicts)}\n")

        # Section 1: Definition Conflicts
        if def_conflicts:
            print("-----------------------------------------------------------------")
            print("🚨 1. DEFINITION CONFLICTS ACROSS DOMAINS (CONSOLIDATED)")
            print("-----------------------------------------------------------------")
            for idx, c in enumerate(def_conflicts, 1):
                level_badge = "🔴 SEVERE" if c["conflict_level"] == "SEVERE" else "🟡 MODERATE"
                print(f"[{idx}] Term: {c['term_id']} ({level_badge} | Similarity: {int(c['similarity']*100)}%)")
                print(f"    • Domain [{c['domain_a']}]:")
                print(f"      \"{c['definition_a']}\"")
                print(f"    • Domain [{c['domain_b']}]:")
                print(f"      \"{c['definition_b']}\"\n")
            #for idx, c in enumerate(def_conflicts, 1):
            #    level_badge = "🔴 SEVERE" if c["conflict_level"] == "SEVERE" else "🟡 MODERATE"
            #    print(f"[{idx}] Term: {c['term_id']} ({level_badge} | Min Similarity: {int(c['min_similarity']*100)}%)")
            #    print(f"    URI: {c['uri']}")
            #    for d_entry in c["definitions"]:
            #        domains_str = ", ".join(d_entry["domains"])
            #        print(f"    • in [{domains_str}]:")
            #        print(f"      \"{d_entry['text']}\"")
            #    print()
        else:
            print("✅ No conflicting definitions detected across domains!\n")

        # Section 2: Superclass Conflicts
        if super_conflicts:
            print("-----------------------------------------------------------------")
            print("⚠️ 2. SUPERCLASS HIERARCHY DISCREPANCIES")
            print("-----------------------------------------------------------------")
            for idx, s in enumerate(super_conflicts, 1):
                print(f"[{idx}] Term: {s['term_id']}")
                for dom, parents in s["hierarchies"].items():
                    print(f"    • in [{dom}]: subClassOf -> {', '.join(parents)}")
            #for idx, s in enumerate(super_conflicts, 1):
            #    print(f"[{idx}] Term: {s['term_id']}")
            #    print(f"    URI: {s['uri']}")
            #    for dom, parents in s["hierarchies"].items():
            #        print(f"    • in [{dom}]: subClassOf -> {', '.join(parents)}")
                print()
        else:
            print("✅ All shared terms maintain consistent superclass hierarchies!\n")

        # Section 3: Label Conflicts
        if lbl_conflicts:
            print("-----------------------------------------------------------------")
            print("ℹ️ 3. LABEL DISCREPANCIES (CONSOLIDATED)")
            print("-----------------------------------------------------------------")
            #for idx, l in enumerate(lbl_conflicts, 1):
            for idx, l in enumerate(lbl_conflicts, 1):
                print(f"[{idx}] Term: {l['term_id']} -> Alternate Labels: {l['labels']} (in {l['domains']})")
            #    print(f"[{idx}] Term: {l['term_id']}")
            #    print(f"    URI: {l['uri']}")
            #    for l_entry in l["labels"]:
            #        domains_str = ", ".join(l_entry["domains"])
            #        print(f"    • Label: \"{l_entry['text']}\" (used in [{domains_str}])")
                print()
        else:
            print("✅ All shared terms maintain consistent human labels!\n")

        # Export if requested
        if export_json:
            report_data = {
                "definition_conflicts": def_conflicts,
                "superclass_conflicts": super_conflicts,
                "label_conflicts": lbl_conflicts
            }
            with open(export_json, "w", encoding="utf-8") as f:
                json.dump(report_data, f, indent=2)
            print(f"💾 Full audit results exported to: {export_json}")


if __name__ == "__main__":
    import sys
    
    # Get onto_management/ root path relative to this script (src/check_domain_conflicts.py)
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_domains_path = os.path.join(base_dir, "domains")
    default_master_path = os.path.join(base_dir, "MDS_Onto.ttl")
    default_export_path = os.path.join(base_dir, "reports", "ontology_conflicts.json")

    parser = argparse.ArgumentParser(description="Audit MDS_Onto for cross-domain term conflicts.")
    parser.add_argument("--mode", choices=["domains", "master"], default="domains",
                        help="Scan mode: 'domains' to check domains/ folder, 'master' to scan MDS_Onto.ttl directly.")
    parser.add_argument("--path", help="Path to the 'domains' folder or 'MDS_Onto.ttl'.")
    parser.add_argument("--threshold", type=float, default=0.85,
                        help="Similarity ratio threshold below which definitions are flagged as conflicting (default: 0.85).")
    parser.add_argument("--export", help="Path to save the JSON conflict report.")
    parser.add_argument("--fail-on-severe", action="store_true",
                        help="Exit with code 1 if any SEVERE definition conflicts are found.")

    args = parser.parse_args()

    # Resolve paths dynamically
    resolved_path = args.path if args.path else (default_domains_path if args.mode == "domains" else default_master_path)
    resolved_export = args.export if args.export else default_export_path

    # Ensure reports directory exists if exporting there
    if resolved_export:
        os.makedirs(os.path.dirname(resolved_export), exist_ok=True)

    auditor = OntologyConflictAuditor(similarity_threshold=args.threshold)

    if args.mode == "domains":
        auditor.scan_domain_folder(resolved_path)
    else:
        auditor.scan_master_file(resolved_path)

    d_conflicts, s_conflicts, l_conflicts = auditor.find_conflicts()
    auditor.generate_report(d_conflicts, s_conflicts, l_conflicts, export_json=resolved_export)
    print(f"💾 Conflict report successfully exported to: {resolved_export}")

    # Halt pipeline builds if severe structural or semantic conflicts are found
    if args.fail_on_severe and any(c["conflict_level"] == "SEVERE" for c in d_conflicts):
        print("🔴 Severe conflicts found! Failing pipeline execution.")
        sys.exit(1)