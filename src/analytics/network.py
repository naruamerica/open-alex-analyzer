"""Phase 5 Network Analysis: Co-authorship Network & Citation Network using NetworkX and PyVis."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

import networkx as nx
import pandas as pd
from pyvis.network import Network

from src.analytics.common_filters import LocalFilter
from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session

COMMUNITY_PALETTE = [
    "#1B365D",
    "#2B6CB0",
    "#0D9488",
    "#D97706",
    "#7C3AED",
    "#DC2626",
    "#2563EB",
    "#059669",
    "#DB2777",
    "#475569",
]


def _color_for_index(idx: int) -> str:
    return COMMUNITY_PALETTE[idx % len(COMMUNITY_PALETTE)]


def render_pyvis_html(
    graph: nx.Graph,
    height: str = "600px",
    directed: bool = False,
) -> str:
    """Convert a NetworkX graph with node/edge visual attributes into interactive PyVis HTML."""
    net = Network(
        height=height,
        width="100%",
        bgcolor="#FFFFFF",
        font_color="#1E293B",
        directed=directed,
        notebook=False,
    )
    net.barnes_hut(
        gravity=-4500,
        central_gravity=0.25,
        spring_length=130,
        spring_strength=0.04,
        damping=0.09,
    )

    for node_id, attrs in graph.nodes(data=True):
        net.add_node(
            str(node_id),
            label=str(attrs.get("label", node_id)),
            title=str(attrs.get("title", node_id)),
            size=float(attrs.get("size", 14)),
            color=str(attrs.get("color", "#1B365D")),
        )

    for u, v, attrs in graph.edges(data=True):
        weight = float(attrs.get("weight", 1.0))
        net.add_edge(
            str(u),
            str(v),
            value=weight,
            title=str(attrs.get("title", f"Weight: {int(weight)}")),
            color="#94A3B8",
        )

    return net.generate_html()


class NetworkAnalyzer:
    """Constructs Co-authorship and Citation networks with community detection & centrality metrics."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path

    # ------------------------------------------------------------------
    # 4-13. Co-authorship Network
    # ------------------------------------------------------------------
    def build_coauthorship_network(
        self,
        flt: LocalFilter,
        min_coauthorships: int = 1,
        max_nodes: int = 80,
        size_by: str = "works_count",  # "works_count" | "total_citations"
    ) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                f"""
                SELECT DISTINCT wa.work_id, wa.author_id, a.display_name AS author_name,
                       w.cited_by_count
                FROM work_authorships wa
                JOIN authors a ON wa.author_id = a.id
                JOIN works w ON wa.work_id = w.id
                WHERE {where_sql}
                """,
                params,
            ).fetchall()

        if not rows:
            return {
                "graph": nx.Graph(),
                "nodes_df": pd.DataFrame(),
                "edges_df": pd.DataFrame(),
                "community_count": 0,
            }

        authors_by_work: dict[str, list[str]] = defaultdict(list)
        author_names: dict[str, str] = {}
        author_works: dict[str, set[str]] = defaultdict(set)
        author_cites: dict[str, int] = defaultdict(int)

        for r in rows:
            wid = r["work_id"]
            aid = r["author_id"]
            authors_by_work[wid].append(aid)
            author_names[aid] = r["author_name"]
            if wid not in author_works[aid]:
                author_works[aid].add(wid)
                author_cites[aid] += int(r["cited_by_count"] or 0)

        # Count undirected co-authorship edges (skip hyper-authored works > 50 authors per paper for performance)
        edge_counter: Counter[tuple[str, str]] = Counter()
        skipped_hyper = 0
        for wid, aids in authors_by_work.items():
            uniq = sorted(set(aids))
            if len(uniq) > 50:
                skipped_hyper += 1
                continue
            for a, b in combinations(uniq, 2):
                edge_counter[(a, b)] += 1

        filtered_edges = [
            (a, b, w) for (a, b), w in edge_counter.items() if w >= int(min_coauthorships)
        ]

        G_full = nx.Graph()
        for a, b, w in filtered_edges:
            G_full.add_edge(a, b, weight=w)

        if G_full.number_of_nodes() == 0:
            return {
                "graph": G_full,
                "nodes_df": pd.DataFrame(),
                "edges_df": pd.DataFrame(),
                "community_count": 0,
                "skipped_hyper_works": skipped_hyper,
            }

        # Restrict to top `max_nodes` authors by selected size metric + degree
        if G_full.number_of_nodes() > max_nodes:
            ranked_nodes = sorted(
                G_full.nodes(),
                key=lambda n: (
                    len(author_works[n]) if size_by == "works_count" else author_cites[n],
                    G_full.degree(n, weight="weight"),
                ),
                reverse=True,
            )[:max_nodes]
            G = G_full.subgraph(ranked_nodes).copy()
        else:
            G = G_full

        # Community detection
        communities = list(nx.algorithms.community.greedy_modularity_communities(G, weight="weight"))
        node_community: dict[str, int] = {}
        for cid, comm in enumerate(communities, start=1):
            for node in comm:
                node_community[node] = cid

        # Centrality metrics
        deg_cent = nx.degree_centrality(G)
        bet_cent = nx.betweenness_centrality(G, weight="weight") if G.number_of_nodes() <= 300 else {}

        # Visual scaling
        raw_sizes = {
            n: (len(author_works[n]) if size_by == "works_count" else author_cites[n])
            for n in G.nodes()
        }
        max_sz = max(raw_sizes.values()) if raw_sizes else 1

        node_rows = []
        for n in G.nodes():
            wc = len(author_works[n])
            tc = author_cites[n]
            cid = node_community.get(n, 1)
            w_deg = int(G.degree(n, weight="weight"))
            scaled_size = 12.0 + 26.0 * (raw_sizes[n] / max(1, max_sz))
            G.nodes[n]["label"] = author_names.get(n, n)
            G.nodes[n]["size"] = scaled_size
            G.nodes[n]["color"] = _color_for_index(cid - 1)
            G.nodes[n]["title"] = (
                f"{author_names.get(n, n)} ({n.split('/')[-1]})\n"
                f"Works: {wc} | Citations: {tc} | Co-authorships: {w_deg} | Community: {cid}"
            )
            node_rows.append(
                {
                    "author_id": n,
                    "author_name": author_names.get(n, n),
                    "community": cid,
                    "works_count": wc,
                    "total_citations": tc,
                    "coauthor_degree": G.degree(n),
                    "weighted_coauthorships": w_deg,
                    "degree_centrality": round(float(deg_cent.get(n, 0.0)), 4),
                    "betweenness_centrality": round(float(bet_cent.get(n, 0.0)), 4),
                }
            )

        edge_rows = []
        for u, v, attrs in G.edges(data=True):
            w = int(attrs.get("weight", 1))
            attrs["title"] = f"{author_names.get(u, u)} ↔ {author_names.get(v, v)}: {w} joint works"
            edge_rows.append(
                {
                    "author_a": author_names.get(u, u),
                    "author_b": author_names.get(v, v),
                    "coauthored_works": w,
                }
            )

        nodes_df = pd.DataFrame(node_rows).sort_values(
            ["degree_centrality", "works_count"], ascending=[False, False]
        ).reset_index(drop=True)
        edges_df = pd.DataFrame(edge_rows).sort_values("coauthored_works", ascending=False).reset_index(drop=True)

        return {
            "graph": G,
            "nodes_df": nodes_df,
            "edges_df": edges_df,
            "community_count": len(communities),
            "skipped_hyper_works": skipped_hyper,
        }

    # ------------------------------------------------------------------
    # 4-14. Citation Network (Paper-to-Paper Directed Network)
    # ------------------------------------------------------------------
    def build_citation_network(
        self,
        flt: LocalFilter,
        max_nodes: int = 100,
    ) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            work_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id, w.title, w.publication_year, w.cited_by_count, w.fwci,
                           s.display_name AS journal_name,
                           COALESCE(t.display_name, 'Unclassified') AS primary_topic,
                           COALESCE(t.field_name, 'Unclassified') AS field_name
                    FROM works w
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    ORDER BY w.cited_by_count DESC
                    """,
                    params,
                ).fetchall()
            ]

            if not work_rows:
                return {"graph": nx.DiGraph(), "nodes_df": pd.DataFrame(), "edges_df": pd.DataFrame()}

            work_map = {r["id"]: r for r in work_rows}
            work_ids = list(work_map.keys())
            ph = ",".join("?" for _ in work_ids)

            edge_rows_raw = conn.execute(
                f"""
                SELECT citing_work_id, cited_work_id
                FROM citations
                WHERE citing_work_id IN ({ph}) AND cited_work_id IN ({ph})
                """,
                work_ids + work_ids,
            ).fetchall()

        G_full = nx.DiGraph()
        for r in edge_rows_raw:
            if r["citing_work_id"] != r["cited_work_id"]:
                G_full.add_edge(r["citing_work_id"], r["cited_work_id"], weight=1)

        if G_full.number_of_nodes() == 0:
            return {
                "graph": G_full,
                "nodes_df": pd.DataFrame(),
                "edges_df": pd.DataFrame(),
                "filtered_works_count": len(work_rows),
            }

        if G_full.number_of_nodes() > max_nodes:
            ranked = sorted(
                G_full.nodes(),
                key=lambda n: (G_full.in_degree(n), work_map[n]["cited_by_count"] or 0),
                reverse=True,
            )[:max_nodes]
            G = G_full.subgraph(ranked).copy()
        else:
            G = G_full

        pagerank = nx.pagerank(G) if G.number_of_nodes() > 0 else {}

        # Color by primary_topic
        topics_present = sorted({work_map[n]["primary_topic"] for n in G.nodes()})
        topic_color = {tp: _color_for_index(i) for i, tp in enumerate(topics_present)}

        max_cites = max((work_map[n]["cited_by_count"] or 0) for n in G.nodes()) or 1

        node_rows = []
        for n in G.nodes():
            w = work_map[n]
            cites = int(w["cited_by_count"] or 0)
            in_deg = G.in_degree(n)
            out_deg = G.out_degree(n)
            pr = float(pagerank.get(n, 0.0))
            short_title = (w["title"] or n)[:32] + ("..." if len(w["title"] or "") > 32 else "")
            G.nodes[n]["label"] = f"{short_title} ({w['publication_year'] or ''})"
            G.nodes[n]["size"] = 12.0 + 26.0 * (cites / max(1, max_cites))
            G.nodes[n]["color"] = topic_color[w["primary_topic"]]
            G.nodes[n]["title"] = (
                f"{w['title']}\n"
                f"Journal: {w['journal_name'] or 'N/A'} ({w['publication_year']})\n"
                f"Topic: {w['primary_topic']}\n"
                f"Total Citations: {cites} | In-Network Citations: {in_deg} | PageRank: {pr:.4f}"
            )
            node_rows.append(
                {
                    "work_id": n,
                    "title": w["title"],
                    "journal_name": w["journal_name"],
                    "publication_year": w["publication_year"],
                    "primary_topic": w["primary_topic"],
                    "total_citations": cites,
                    "in_network_citations": in_deg,
                    "out_network_references": out_deg,
                    "pagerank": round(pr, 4),
                }
            )

        edge_list = [
            {
                "citing_title": work_map[u]["title"],
                "cited_title": work_map[v]["title"],
                "citing_year": work_map[u]["publication_year"],
                "cited_year": work_map[v]["publication_year"],
            }
            for u, v in G.edges()
        ]

        nodes_df = pd.DataFrame(node_rows).sort_values(
            ["in_network_citations", "pagerank", "total_citations"],
            ascending=[False, False, False],
        ).reset_index(drop=True)

        return {
            "graph": G,
            "nodes_df": nodes_df,
            "edges_df": pd.DataFrame(edge_list),
            "filtered_works_count": len(work_rows),
            "topic_colors": topic_color,
        }
