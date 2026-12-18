"""Advanced Network Science Algorithms: Adamic-Adar Link Prediction, Bridge Nodes & Communities."""

from __future__ import annotations

import math
from typing import Any

import networkx as nx
from networkx.algorithms import community


def predict_hidden_links(g: nx.Graph, top_k: int = 10) -> list[dict[str, Any]]:
    """Predict missing/implicit connections between unconnected nodes using Adamic-Adar & Jaccard.

    In OSINT, sharing a rare neighbor (e.g., a small university lab or specific project)
    is weighted exponentially higher than sharing a common hub (e.g., a major city).
    """
    simple_g = nx.Graph(g)
    if simple_g.number_of_nodes() < 3:
        return []

    predictions: list[dict[str, Any]] = []
    nodes = list(simple_g.nodes())

    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            u, v = nodes[i], nodes[j]
            if simple_g.has_edge(u, v):
                continue
            common = list(nx.common_neighbors(simple_g, u, v))
            if not common:
                continue

            # Adamic-Adar index: sum(1 / log(degree(w))) over common neighbors w
            aa_score = 0.0
            bridge_labels: list[str] = []
            for w in common:
                deg_w = simple_g.degree(w)
                aa_score += 1.0 / math.log(max(2.0, float(deg_w)))
                bridge_labels.append(str(simple_g.nodes[w].get("label", w)))

            deg_u = simple_g.degree(u)
            deg_v = simple_g.degree(v)
            union_size = deg_u + deg_v - len(common)
            jaccard = len(common) / max(1, union_size)

            combined_prob = round(min(0.99, 1.0 - math.exp(-0.6 * aa_score) + 0.2 * jaccard), 4)
            predictions.append(
                {
                    "source_id": u,
                    "source_label": simple_g.nodes[u].get("label", u),
                    "target_id": v,
                    "target_label": simple_g.nodes[v].get("label", v),
                    "adamic_adar_score": round(aa_score, 4),
                    "jaccard_score": round(jaccard, 4),
                    "predicted_probability": combined_prob,
                    "shared_bridges": bridge_labels,
                }
            )

    predictions.sort(key=lambda x: x["adamic_adar_score"], reverse=True)
    return predictions[:top_k]


def analyze_communities_and_bridges(g: nx.Graph) -> dict[str, Any]:
    """Identify tight entity clusters and high-betweenness 'bridge' nodes connecting them."""
    simple_g = nx.Graph(g)
    if simple_g.number_of_nodes() == 0:
        return {"communities": [], "bridge_nodes": []}

    comm_sets = list(community.label_propagation_communities(simple_g))
    communities_out: list[dict[str, Any]] = []
    for idx, cset in enumerate(comm_sets):
        members = [
            {
                "id": nid,
                "label": simple_g.nodes[nid].get("label", nid),
                "type": simple_g.nodes[nid].get("type", "Unknown"),
            }
            for nid in cset
        ]
        communities_out.append({"community_id": idx, "size": len(members), "members": members})

    betweenness = nx.betweenness_centrality(simple_g)
    bridges = [
        {
            "node_id": nid,
            "label": simple_g.nodes[nid].get("label", nid),
            "type": simple_g.nodes[nid].get("type", "Unknown"),
            "betweenness_centrality": round(score, 4),
        }
        for nid, score in sorted(betweenness.items(), key=lambda item: item[1], reverse=True)
        if score > 0
    ]

    return {
        "communities": communities_out,
        "bridge_nodes": bridges[:10],
    }


def find_shortest_paths_between_entities(
    global_graph: dict[str, Any],
    source_query: str,
    target_query: str,
    *,
    max_hops: int = 5,
    max_paths: int = 5,
) -> dict[str, Any]:
    """Find weighted shortest connection chains across single or cross-workspace master graphs."""
    from app.core.normalizer import normalize_text

    nodes = global_graph.get("nodes") or []
    edges = global_graph.get("edges") or []
    src_q = (source_query or "").strip()
    tgt_q = (target_query or "").strip()
    if not src_q or not tgt_q or not nodes:
        return {"ok": False, "error": "Missing source/target query or empty graph", "paths": []}

    g = nx.Graph()
    nodes_by_id: dict[str, dict[str, Any]] = {}
    for n in nodes:
        nid = str(n["id"])
        nodes_by_id[nid] = n
        g.add_node(nid, label=str(n.get("label") or nid), type=str(n.get("type") or "Org"))

    for e in edges:
        u = str(e.get("source_id") or "")
        v = str(e.get("target_id") or "")
        if u not in nodes_by_id or v not in nodes_by_id or u == v:
            continue
        status = str(e.get("status") or "VERIFIED").upper()
        rel = str(e.get("relation") or "")
        w = 1.0 if status == "VERIFIED" else (1.2 if rel.startswith("SHARED_") else 1.6)
        # Keep lower-weight edge metadata when parallel edges collapse into undirected NetworkX graph
        if not g.has_edge(u, v) or w < g[u][v].get("weight", 9.9):
            g.add_edge(
                u,
                v,
                weight=w,
                relation=rel,
                status=status,
                workspace_name=str(e.get("workspace_name") or ""),
                evidence_quote=str(e.get("evidence_quote") or ""),
                source_url=str(e.get("source_url") or ""),
            )

    def _resolve_node(q: str) -> dict[str, Any] | None:
        if q in nodes_by_id:
            return nodes_by_id[q]
        nq = normalize_text(q)
        if not nq:
            return None
        scored: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
        for n in nodes:
            lbl = str(n.get("label") or "")
            nl = normalize_text(lbl)
            if not nl:
                continue
            deg = g.degree(str(n["id"]))
            if nl == nq:
                scored.append(((3, deg, -len(lbl)), n))
            elif nq in nl:
                scored.append(((2, deg, -len(lbl)), n))
            elif all(tok in nl for tok in nq.split() if len(tok) >= 2):
                scored.append(((1, deg, -len(lbl)), n))
        if not scored:
            return None
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]

    src_node = _resolve_node(src_q)
    tgt_node = _resolve_node(tgt_q)
    if not src_node or not tgt_node:
        return {
            "ok": False,
            "error": f"Could not resolve entity: {'source' if not src_node else 'target'}",
            "source": src_node,
            "target": tgt_node,
            "paths": [],
        }

    src_id = str(src_node["id"])
    tgt_id = str(tgt_node["id"])
    if src_id == tgt_id:
        return {
            "ok": True,
            "source": src_node,
            "target": tgt_node,
            "path_count": 1,
            "paths": [{"hops": 0, "weight": 0.0, "node_ids": [src_id], "nodes": [src_node], "steps": []}],
        }

    safe_hops = max(1, min(int(max_hops or 5), 7))
    safe_paths = max(1, min(int(max_paths or 5), 10))
    paths_out: list[dict[str, Any]] = []
    try:
        for path in nx.shortest_simple_paths(g, src_id, tgt_id, weight="weight"):
            hops = len(path) - 1
            if hops > safe_hops:
                break
            steps: list[dict[str, Any]] = []
            total_w = 0.0
            for i in range(hops):
                u, v = path[i], path[i + 1]
                edata = g.get_edge_data(u, v) or {}
                total_w += float(edata.get("weight", 1.0))
                steps.append(
                    {
                        "from_id": u,
                        "from_label": nodes_by_id[u]["label"],
                        "relation": str(edata.get("relation") or "RELATED_TO"),
                        "to_id": v,
                        "to_label": nodes_by_id[v]["label"],
                        "status": str(edata.get("status") or ""),
                        "workspace_name": str(edata.get("workspace_name") or ""),
                        "evidence_quote": str(edata.get("evidence_quote") or "")[:200],
                        "source_url": str(edata.get("source_url") or ""),
                    }
                )
            paths_out.append(
                {
                    "hops": hops,
                    "weight": round(total_w, 2),
                    "node_ids": [str(nid) for nid in path],
                    "nodes": [
                        {
                            "id": str(nid),
                            "label": nodes_by_id[nid]["label"],
                            "type": nodes_by_id[nid].get("type", "Org"),
                            "workspace_names": nodes_by_id[nid].get("workspace_names", []),
                        }
                        for nid in path
                    ],
                    "steps": steps,
                }
            )
            if len(paths_out) >= safe_paths:
                break
    except nx.NetworkXNoPath:
        paths_out = []

    return {
        "ok": True,
        "source": {"id": src_id, "label": src_node["label"], "type": src_node.get("type")},
        "target": {"id": tgt_id, "label": tgt_node["label"], "type": tgt_node.get("type")},
        "path_count": len(paths_out),
        "paths": paths_out,
    }


def build_agent_graph_intelligence(
    store: Any,
    workspace_id: str,
    *,
    scope: str = "workspace",
    top_k_links: int = 12,
) -> dict[str, Any]:
    """Compute Adamic-Adar predictions, community clusters, bridge nodes, and verification leads for MCP Agents."""
    clean_scope = "global" if str(scope or "").strip().lower() == "global" else "workspace"
    safe_k = max(1, min(int(top_k_links or 12), 40))

    g = nx.Graph()
    edges_list: list[dict[str, Any]] = []
    nodes_by_id: dict[str, dict[str, Any]] = {}
    dossier_items: list[dict[str, Any]] = []

    if clean_scope == "global":
        global_g = store.build_global_master_graph(limit_nodes=240)
        for n in global_g.get("nodes") or []:
            nid = str(n["id"])
            nodes_by_id[nid] = n
            g.add_node(nid, label=str(n.get("label") or nid), type=str(n.get("type") or "Org"))
        for e in global_g.get("edges") or []:
            u = str(e.get("source_id") or "")
            v = str(e.get("target_id") or "")
            if u in nodes_by_id and v in nodes_by_id and u != v:
                g.add_edge(u, v, relation=str(e.get("relation") or ""))
                edges_list.append(e)
        if workspace_id:
            dossier_items = store.list_dossier_items(workspace_id)
    else:
        snap = store.get_graph(workspace_id)
        if not snap:
            return {"ok": False, "error": f"Workspace not found: {workspace_id}"}
        g = store.to_networkx(workspace_id)
        for n in snap.nodes:
            nodes_by_id[n.id] = {
                "id": n.id,
                "label": n.label,
                "type": n.type,
                "confidence": n.confidence,
            }
        for e in snap.edges:
            edges_list.append(
                {
                    "id": e.id,
                    "workspace_id": e.workspace_id,
                    "source_id": e.source_id,
                    "target_id": e.target_id,
                    "relation": e.relation,
                    "confidence": e.confidence,
                    "status": e.status,
                    "evidence_quote": e.evidence_quote,
                    "source_url": e.source_url,
                }
            )
        dossier_items = store.list_dossier_items(workspace_id)

    raw_preds = predict_hidden_links(g, top_k=safe_k)
    predicted_links: list[dict[str, Any]] = []
    for p in raw_preds:
        src_lbl = str(p["source_label"]).strip()
        tgt_lbl = str(p["target_label"]).strip()
        bridges = [str(b).strip() for b in (p.get("shared_bridges") or []) if str(b).strip()]
        queries = [f'"{src_lbl}" "{tgt_lbl}"']
        if bridges:
            queries.append(f'"{src_lbl}" "{bridges[0]}" "{tgt_lbl}"')
        predicted_links.append(
            {
                **p,
                "pair_key": f"{p['source_id']}|{p['target_id']}",
                "suggested_search_queries": queries,
            }
        )

    comm_raw = analyze_communities_and_bridges(g)
    raw_comms = sorted(comm_raw.get("communities") or [], key=lambda c: (-c.get("size", 0), c.get("community_id", 0)))
    communities: list[dict[str, Any]] = []
    node_community_map: dict[str, int] = {}
    for idx, c in enumerate(raw_comms):
        members = list(c.get("members") or [])
        hub = max(members, key=lambda m: g.degree(str(m["id"]))) if members else {"label": f"Cluster #{idx + 1}"}
        for m in members:
            node_community_map[str(m["id"])] = idx
        communities.append(
            {
                "community_id": idx,
                "size": len(members),
                "hub_label": str(hub.get("label") or f"Cluster #{idx + 1}"),
                "members": members,
            }
        )

    unverified_edges: list[dict[str, Any]] = []
    for e in edges_list:
        st = str(e.get("status") or "VERIFIED").upper()
        if st != "VERIFIED":
            s_lbl = str((nodes_by_id.get(str(e["source_id"])) or {}).get("label") or e["source_id"])
            t_lbl = str((nodes_by_id.get(str(e["target_id"])) or {}).get("label") or e["target_id"])
            unverified_edges.append(
                {
                    "edge_id": str(e.get("id") or ""),
                    "source_id": str(e["source_id"]),
                    "source_label": s_lbl,
                    "target_id": str(e["target_id"]),
                    "target_label": t_lbl,
                    "relation": str(e.get("relation") or "RELATED_TO"),
                    "status": st,
                    "confidence": float(e.get("confidence") or 0.5),
                    "evidence_quote": str(e.get("evidence_quote") or ""),
                    "source_url": str(e.get("source_url") or ""),
                    "suggested_search_query": f'"{s_lbl}" "{t_lbl}"',
                }
            )
    unverified_edges.sort(key=lambda x: x["confidence"])

    isolated_nodes = [
        {"id": nid, "label": nd["label"], "type": nd.get("type", "Entity"), "degree": g.degree(nid)}
        for nid, nd in nodes_by_id.items()
        if nid in g and g.degree(nid) <= 1
    ][:10]

    verify_dossier_leads = [
        {
            "id": d.get("id"),
            "field_key": d.get("field_key"),
            "field_value": str(d.get("field_value") or "")[:160],
        }
        for d in dossier_items
        if "[CẦN XÁC MINH]" in str(d.get("field_value") or "").upper()
        or "[NEEDS VERIFICATION]" in str(d.get("field_value") or "").upper()
    ][:10]

    next_mcp_actions: list[dict[str, Any]] = []
    for ue in unverified_edges[:3]:
        next_mcp_actions.append(
            {
                "kind": "verify_edge",
                "priority": "high",
                "reason": f"Cạnh '{ue['source_label']} -> {ue['target_label']}' đang ở trạng thái {ue['status']}",
                "suggested_tool": "dupin_batch_pipeline",
                "arguments": {"workspace_id": workspace_id, "searches": [ue["suggested_search_query"]]},
                "followup_tool": "dupin_verify_graph_edge",
                "edge_id": ue["edge_id"],
            }
        )
    for pl in predicted_links[:3]:
        next_mcp_actions.append(
            {
                "kind": "investigate_predicted_link",
                "priority": "medium" if pl["predicted_probability"] < 0.7 else "high",
                "reason": (
                    f"Dự đoán liên kết ẩn ({round(pl['predicted_probability'] * 100)}%) "
                    f"giữa '{pl['source_label']}' và '{pl['target_label']}' qua {', '.join(pl['shared_bridges'][:2])}"
                ),
                "suggested_tool": "dupin_batch_pipeline",
                "arguments": {"workspace_id": workspace_id, "searches": pl["suggested_search_queries"][:1]},
                "followup_tool": "dupin_upsert_graph_batch",
            }
        )

    return {
        "ok": True,
        "workspace_id": workspace_id,
        "scope": clean_scope,
        "node_count": g.number_of_nodes(),
        "edge_count": g.number_of_edges(),
        "predicted_hidden_links": predicted_links,
        "communities": communities,
        "node_community_map": node_community_map,
        "bridge_nodes": comm_raw.get("bridge_nodes") or [],
        "unverified_edges": unverified_edges,
        "investigation_gaps": {
            "low_degree_nodes": isolated_nodes,
            "dossier_needs_verification": verify_dossier_leads,
        },
        "next_mcp_actions": next_mcp_actions,
    }
