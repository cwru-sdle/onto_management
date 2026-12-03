"""
src/mds_onto_manager.py
MDS-Onto Manager

"""

import os
import re
from collections import defaultdict
from pathlib import Path
from rdflib import Dataset, Graph, Namespace, URIRef, BNode, RDF, RDFS, OWL
from FAIRLinked.InterfaceMDS.load_mds_ontology import load_mds_ontology_graph

# Standard and project namespaces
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
    "geosparql": "http://www.opengis.net/ont/geosparql#", #geosparql: <http://www.opengis.net/ont/geosparql#>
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

# Unwanted rdflib built-in default prefixes to strictly ignore
RDFLIB_DEFAULT_IGNORE = {
    "brick", "csvw", "dcam", "dcmitype", "doap", "geo", "odrl",
    "org", "prof", "qb", "schema", "sh", "sosa", "ssn", "time",
    "vann", "void", "wgs", "xml"
}

MDS = Namespace(CORE_NAMESPACES["mds"])
MDSDOM = Namespace(CORE_NAMESPACES["mdsdom"])


class MDSOntologyManager:
    def __init__(self, master_ttl_path: str = "MDS_Onto.ttl", output_dir: str = "domains"):
        self.master_ttl_path = master_ttl_path
        self.output_dir = output_dir

        self.dataset = Dataset()
        self.namespaces = dict(CORE_NAMESPACES)

        self.domain_hierarchy = defaultdict(list)
        self.top_level_domains = []
        self.all_domain_uris = set()

        self.HEADER_GRAPH_URI = URIRef(str(MDSDOM) + "_HeaderAndTaxonomy")
        self.UNSPECIFIED_GRAPH_URI = URIRef(str(MDSDOM) + "_NoDomainSpecified")

    def _bind_prefixes(self, graph: Graph):
        """Binds all authoritative and discovered namespaces to a Graph."""
        for prefix, ns in self.namespaces.items():
            graph.bind(prefix, Namespace(ns), override=True)

    def _copy_subject_with_bnodes(self, source_graph: Graph, subject, target_graph: Graph):
        """Recursively copies all triples for a subject including Blank Nodes."""
        def copy_bnode(bnode):
            for s, p, o in source_graph.triples((bnode, None, None)):
                if (s, p, o) not in target_graph:
                    target_graph.add((s, p, o))
                if isinstance(o, BNode):
                    copy_bnode(o)

        for s, p, o in source_graph.triples((subject, None, None)):
            target_graph.add((s, p, o))
            if isinstance(o, BNode):
                copy_bnode(o)

    def _discover_hierarchy(self, g: Graph):
        """Builds the Parent Domain -> Sub-Domain tree from mdsdom: classes."""
        self.domain_hierarchy.clear()
        self.top_level_domains.clear()
        self.all_domain_uris.clear()

        for s in g.subjects(RDF.type, OWL.Class):
            if str(s).startswith(str(MDSDOM)):
                self.all_domain_uris.add(s)

        for o in g.objects(None, MDS.inDomain):
            if str(o).startswith(str(MDSDOM)):
                self.all_domain_uris.add(o)

        children = set()
        for dom_uri in sorted(self.all_domain_uris, key=lambda x: str(x)):
            parent_uris = [
                p for p in g.objects(dom_uri, RDFS.subClassOf)
                if str(p).startswith(str(MDSDOM))
            ]
            if parent_uris:
                for parent in parent_uris:
                    self.domain_hierarchy[parent].append(dom_uri)
                    children.add(dom_uri)

        self.top_level_domains = sorted(
            [d for d in self.all_domain_uris if d not in children],
            key=lambda x: str(x)
        )

    def split_into_named_graphs(self):
        """Parses MDS_Onto.ttl and exports hierarchical domain files."""
        master_graph = load_mds_ontology_graph()
        #master_graph.parse(self.master_ttl_path, format="turtle")

        # Absorb any additional prefixes found in the master file
        # When parsing namespaces from files:
        for prefix, ns in master_graph.namespaces():
            if prefix and str(ns) and prefix not in RDFLIB_DEFAULT_IGNORE:
                self.namespaces[prefix] = str(ns)

        self._discover_hierarchy(master_graph)
        os.makedirs(self.output_dir, exist_ok=True)

        # 1. Header & Taxonomy Graph
        header_graph = self.dataset.graph(self.HEADER_GRAPH_URI)
        self._bind_prefixes(header_graph)

        for s in master_graph.subjects(RDF.type, OWL.Ontology):
            self._copy_subject_with_bnodes(master_graph, s, header_graph)
        for s in master_graph.subjects(RDF.type, OWL.AnnotationProperty):
            self._copy_subject_with_bnodes(master_graph, s, header_graph)
        for dom_uri in self.all_domain_uris:
            self._copy_subject_with_bnodes(master_graph, dom_uri, header_graph)

        header_graph.serialize(
            destination=os.path.join(self.output_dir, "_HeaderAndTaxonomy.ttl"),
            format="turtle"
        )

        # 2. Sub-Domain Graphs
        for dom_uri in sorted(self.all_domain_uris, key=lambda x: str(x)):
            ng = self.dataset.graph(dom_uri)
            self._bind_prefixes(ng)
            for subj in master_graph.subjects(MDS.inDomain, dom_uri):
                if subj in self.all_domain_uris:
                    continue
                self._copy_subject_with_bnodes(master_graph, subj, ng)

        # 3. Write hierarchy to disk
        for parent_uri in self.top_level_domains:
            parent_name = str(parent_uri).split("/")[-1].split("#")[-1] #parent_name = str(parent_uri).split("/")[-1]
            parent_dir = os.path.join(self.output_dir, parent_name)
            os.makedirs(parent_dir, exist_ok=True)

            direct_parent_ng = self.dataset.graph(parent_uri)
            if len(direct_parent_ng) > 0:
                direct_file = os.path.join(parent_dir, f"{parent_name}_Direct.ttl")
                direct_parent_ng.serialize(destination=direct_file, format="turtle")

            for child_uri in sorted(self.domain_hierarchy[parent_uri], key=lambda x: str(x)):
                child_name = str(child_uri).split("/")[-1].split("#")[-1] #child_name = str(child_uri).split("/")[-1]
                child_ng = self.dataset.graph(child_uri)
                if len(child_ng) > 0:
                    child_file = os.path.join(parent_dir, f"{child_name}.ttl")
                    child_ng.serialize(destination=child_file, format="turtle")

        # 4. Terms without domain
        unspecified_ng = self.dataset.graph(self.UNSPECIFIED_GRAPH_URI)
        self._bind_prefixes(unspecified_ng)

        for subj in set(master_graph.subjects()):
            if isinstance(subj, BNode) or subj in self.all_domain_uris:
                continue
            if (subj, RDF.type, OWL.Ontology) in master_graph:
                continue
            if (subj, RDF.type, OWL.AnnotationProperty) in master_graph:
                continue
            if (subj, MDS.inDomain, None) not in master_graph:
                self._copy_subject_with_bnodes(master_graph, subj, unspecified_ng)

        if len(unspecified_ng) > 0:
            general_dir = os.path.join(self.output_dir, "General")
            os.makedirs(general_dir, exist_ok=True)
            general_file = os.path.join(general_dir, "General.ttl")
            unspecified_ng.serialize(destination=general_file, format="turtle")

        print(f"✅ Split complete. Domain files written to '{self.output_dir}/'.")

    @staticmethod
    def _strip_prefix_lines(ttl_text: str) -> str:
        """Strips @prefix and PREFIX declarations from serialized Turtle text."""
        lines = ttl_text.splitlines()
        body_lines = [
            line for line in lines
            if not re.match(r"^\s*(@prefix|PREFIX)\s+", line, re.IGNORECASE)
        ]
        return "\n".join(body_lines).strip()

    def _generate_global_prefix_header(self, body_text: str) -> str:
        """
        Dynamically generates the @prefix header block containing ONLY
        namespaces that are actually referenced in the ontology body or are
        part of the core MDS_Onto schema. Suppresses all rdflib built-in junk.
        """
        # Always include the core W3C and MDS_Onto prefixes
        mandatory_prefixes = {"mds", "mdsdom", "owl", "rdf", "rdfs", "xsd", "skos", "geosparql", "goo", "unit", "qudt", "obo"}
        prefix_lines = []

        for prefix, ns in sorted(self.namespaces.items()):
            # 1. Skip known rdflib default clutter
            if prefix in RDFLIB_DEFAULT_IGNORE:
                continue

            # 2. Check if the prefix is mandatory or actually referenced in the body (e.g. "qudt:", "unit:", "obo:")
            is_mandatory = prefix in mandatory_prefixes
            is_used = bool(re.search(r'(?<![/\w])' + re.escape(prefix) + r':', body_text))

            # 3. Skip known rdflib default clutter ONLY if it is NOT used in the body
            if prefix in RDFLIB_DEFAULT_IGNORE and not is_used:
                continue

            if is_mandatory or is_used:
                prefix_lines.append(f"@prefix {prefix}: <{ns}> .")

        return "\n".join(prefix_lines)

    def build_grouped_master_turtle(self, output_master_path: str):
        """
        Reconstructs MDS_Onto.ttl with terms strictly grouped by sub-domain
        and only the relevant prefixes declared at the top.
        """
        body_sections = []
        emitted_subjects: set[URIRef] = set()

        # 1. Header and Taxonomy body (stripped of local @prefixes)
        header_ng = self.dataset.graph(self.HEADER_GRAPH_URI)
        self._bind_prefixes(header_ng)
        header_body = self._strip_prefix_lines(header_ng.serialize(format="turtle"))
        if header_body:
            body_sections.append(header_body)
        # Helper to serialize graph while suppressing already emitted classes
        def serialize_deduplicated_graph(g: Graph) -> str:
            if len(g) == 0:
                return ""
            temp_g = Graph()
            self._bind_prefixes(temp_g)
            
            for s, p, o in g:
                if s in emitted_subjects:
                    continue
                temp_g.add((s, p, o))

            for s in temp_g.subjects(RDF.type, OWL.Class):
                emitted_subjects.add(s)

            if len(temp_g) == 0:
                return ""
            return self._strip_prefix_lines(temp_g.serialize(format="turtle"))

        # 2. Iterate sequentially through Major Domains -> Child Sub-Domains
        for parent_uri in self.top_level_domains:
            parent_name = str(parent_uri).split("/")[-1].split("#")[-1] #parent_name = str(parent_uri).split("/")[-1]
            sub_sections = []

            # Terms directly under parent domain (e.g. General, Analysis)
            direct_ng = self.dataset.graph(parent_uri)
            body = serialize_deduplicated_graph(direct_ng)
            if body:
                sub_sections.append(f"# DOMAIN: {parent_name}\n\n{body}")

            # Terms under each child sub-domain (e.g. EnerMat, Formulation, XRD)
            for child_uri in sorted(self.domain_hierarchy[parent_uri], key=lambda x: str(x)):
                child_name = str(child_uri).split("/")[-1].split("#")[-1] #child_name = str(child_uri).split("/")[-1]
                child_ng = self.dataset.graph(child_uri)
                body = serialize_deduplicated_graph(child_ng)
                if body:
                    sub_sections.append(f"# DOMAIN: {child_name} (Parent: {parent_name})\n\n{body}")

            if sub_sections:
                parent_banner = (
                    f"# ===========================================================================\n"
                    f"# MAJOR DOMAIN: {parent_name}\n"
                    f"# ==========================================================================="
                )
                body_sections.append(parent_banner + "\n\n" + "\n\n".join(sub_sections))

        # 3. Dynamic / Newly Ingested Domains not registered under parent taxonomy
        other_graphs = [
            uri for uri in self.dataset.graphs()
            if uri.identifier not in [self.HEADER_GRAPH_URI, self.UNSPECIFIED_GRAPH_URI]
            and uri.identifier not in self.all_domain_uris
        ]
        for extra_ng in other_graphs:
            domain_name = str(extra_ng.identifier).split("/")[-1].split("#")[-1]
            body = serialize_deduplicated_graph(extra_ng)
            if body:
                body_sections.append(f"# DOMAIN: {domain_name}\n\n{body}")

        # 4. Terms with NO domain specified
        unspecified_ng = self.dataset.graph(self.UNSPECIFIED_GRAPH_URI)
        body = serialize_deduplicated_graph(unspecified_ng)
        if body:
            body_sections.append(f"# NO DOMAIN SPECIFIED / GENERAL\n\n{body}")

        # Combine all body sections into one text block
        full_body_text = "\n\n".join(body_sections)
        prefix_header = self._generate_global_prefix_header(full_body_text)
        full_content = prefix_header + "\n\n" + full_body_text + "\n"

        with open(output_master_path, "w", encoding="utf-8") as f:
            f.write(full_content)

        print(f"✅ Rebuilt grouped master ontology at '{output_master_path}' successfully.")

    def reload_from_subdomain_files_and_rebuild(self, output_master_path: str):
        """Reloads all sub-domain .ttl files from disk and recompiles the master."""
        header_file = os.path.join(self.output_dir, "_HeaderAndTaxonomy.ttl")
        if not os.path.exists(header_file):
            self.split_into_named_graphs()

        header_ng = self.dataset.graph(self.HEADER_GRAPH_URI)
        header_ng.remove((None, None, None))
        header_ng.parse(header_file, format="turtle")

        # Refresh namespaces from the header file + core defaults
        for prefix, ns in header_ng.namespaces():
            if prefix and str(ns):
                self.namespaces[prefix] = str(ns)

        self._discover_hierarchy(header_ng)

        # Track loaded paths to discover any newly ingested domains
        loaded_files = {Path(header_file).resolve()}

        for parent_uri in self.top_level_domains:
            parent_name = str(parent_uri).split("/")[-1].split("#")[-1] #parent_name = str(parent_uri).split("/")[-1]
            parent_dir = os.path.join(self.output_dir, parent_name)

            direct_file = os.path.join(parent_dir, f"{parent_name}_Direct.ttl")
            if os.path.exists(direct_file):
                ng = self.dataset.graph(parent_uri)
                ng.remove((None, None, None))
                ng.parse(direct_file, format="turtle")
                loaded_files.add(Path(direct_file).resolve())

            for child_uri in self.domain_hierarchy[parent_uri]:
                child_name = str(child_uri).split("/")[-1].split("#")[-1] #child_name = str(child_uri).split("/")[-1]
                child_file = os.path.join(parent_dir, f"{child_name}.ttl")
                if os.path.exists(child_file):
                    ng = self.dataset.graph(child_uri)
                    ng.remove((None, None, None))
                    ng.parse(child_file, format="turtle")
                    loaded_files.add(Path(child_file).resolve())
        
        # Load unspecified / general files
        for gen_candidate in [
            os.path.join(self.output_dir, "General", "General.ttl"),
            os.path.join(self.output_dir, "NoDomainSpecified.ttl")
        ]:
            if os.path.exists(gen_candidate):
                unspec_ng = self.dataset.graph(self.UNSPECIFIED_GRAPH_URI)
                unspec_ng.remove((None, None, None))
                unspec_ng.parse(gen_candidate, format="turtle")
                loaded_files.add(Path(gen_candidate).resolve())

        # DYNAMIC DISCOVERY: Load any domain files created by bulk ingest
        for ttl_path in Path(self.output_dir).rglob("*.ttl"):
            if ttl_path.resolve() in loaded_files or ttl_path.name.startswith("_"):
                continue
            dynamic_domain_uri = URIRef(str(MDSDOM) + ttl_path.stem)
            dyn_ng = self.dataset.graph(dynamic_domain_uri)
            dyn_ng.remove((None, None, None))
            dyn_ng.parse(str(ttl_path), format="turtle")

        self.build_grouped_master_turtle(output_master_path)


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="MDS_Onto named graph split and rebuild utility.")
    # Supports both positional (sys.argv[1]) and flagged (--action) commands
    parser.add_argument("command", nargs="?", choices=["split", "rebuild", "compile"], default=None,
                        help="Action to perform: 'split', 'rebuild', or 'compile'")
    parser.add_argument("--action", choices=["split", "rebuild", "compile"], default=None,
                        help="Flagged action to perform.")
    parser.add_argument("--master", default="MDS_Onto.ttl",
                        help="Path to the master compiled ontology file.")
    parser.add_argument("--domains-dir", default="domains",
                        help="Path to the sub-domain directory.")
    args = parser.parse_args()

    action = args.command or args.action or "rebuild"
    mgr = MDSOntologyManager(master_ttl_path=args.master, output_dir=args.domains_dir)
    if action == "split":
        mgr.split_into_named_graphs()
    elif action in ["rebuild", "compile"]:
        mgr.reload_from_subdomain_files_and_rebuild(args.master)