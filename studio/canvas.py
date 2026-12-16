"""Semantic relationships and stable creative input fingerprints."""

import hashlib
import json
from collections import defaultdict, deque

from .db import check

# A pair denotes the dependency first, followed by the node that consumes it.
EDGE_RULES = {
    "contains": (("project", "script"), ("project", "bible"), ("project", "scene"),
                 ("scene", "shot"), ("shot", "generation")),
    "derived_from": (("script", "scene"), ("script", "shot")),
    "uses_character": (("character", "scene"), ("character", "shot")),
    "uses_location": (("location", "scene"), ("location", "shot")),
    "uses_prop": (("prop", "scene"), ("prop", "shot")),
    "uses_visual_bible": (("bible", "scene"), ("bible", "shot")),
    "uses_reference": tuple((kind, target)
                            for kind in ("character", "location", "prop", "keyframe")
                            for target in ("shot", "generation")),
    "generates": (("generation", "take"),),
    "selected_take": (("shot", "take"),),
    "placed_on_timeline": (("take", "timeline"), ("audio", "timeline")),
    "precedes": (("shot", "shot"),),
}
REVERSIBLE = {"derived_from", "uses_character", "uses_location", "uses_prop",
              "uses_visual_bible", "uses_reference", "selected_take"}


def canonical(nodes, edge):
    left, right = nodes.get(edge["source"]), nodes.get(edge["target"])
    if not left or not right or left["id"] == right["id"]:
        return None
    label = edge["label"]
    types = left["type"], right["type"]
    allowed = EDGE_RULES.get(label, ())
    if types in allowed:
        return left["id"], right["id"], label
    if label in REVERSIBLE and types[::-1] in allowed:
        return right["id"], left["id"], label
    return None


def validate_edges(nodes, edges):
    ids = set()
    connections = set()
    graph = defaultdict(list)
    indegree = dict.fromkeys(nodes, 0)
    for edge in edges:
        normalized = canonical(nodes, edge)
        check(normalized is not None, f"连线类型或端点不合法：{edge['id']} ({edge['label']})")
        check(edge["id"] not in ids and normalized not in connections, "存在重复语义连线")
        ids.add(edge["id"])
        connections.add(normalized)
        source, target, label = normalized
        if label == "contains" and nodes[target]["type"] == "shot":
            check(nodes[target]["scene"] == source, "场景连线与镜头所属场景不一致")
        graph[source].append(target)
        indegree[target] += 1

    ready = deque(node for node, degree in indegree.items() if not degree)
    visited = 0
    while ready:
        visited += 1
        for target in graph[ready.popleft()]:
            indegree[target] -= 1
            if not indegree[target]:
                ready.append(target)
    check(visited == len(nodes), "画布存在循环依赖")


def creative_inputs(doc, shot_id):
    nodes = {node["id"]: node for node in doc["nodes"]}
    shot = nodes.get(shot_id)
    check(shot and shot["type"] == "shot", "请选择镜头")
    scene = shot.get("scene")
    consumers = {shot_id, scene}
    # Generation nodes connected by 'contains' may declare reusable references.
    edges = [edge for raw in doc["edges"] if (edge := canonical(nodes, raw))]
    consumers |= {target for source, target, label in edges
                  if source == shot_id and label == "contains" and nodes[target]["type"] == "generation"}
    accepted = {"derived_from", "uses_character", "uses_location", "uses_prop",
                "uses_visual_bible", "uses_reference"}
    links = sorted(set((source, target, label) for source, target, label in edges
                       if target in consumers and label in accepted))
    dependency_ids = {source for source, _, _ in links}
    dependency_ids.update(node["id"] for node in nodes.values() if node["type"] == "bible")
    if scene in nodes:
        dependency_ids.add(scene)
    return shot, [nodes[node_id] for node_id in sorted(dependency_ids)], links


def references_for(shot, context):
    references = set()
    for node in [*context, shot]:
        references.update(image for image in (node.get("frame"), node.get("end")) if image)
        references.update(node.get("reference_images", []))
        if node["type"] == "character":
            costume = shot.get("character_costumes", {}).get(node["id"])
            for variant in node.get("costumes", []):
                if variant["id"] == costume:
                    references.update(variant["reference_images"])
    return references


def input_signature(doc, shot, context, links):
    def upstream(node):
        result = {field: node.get(field) for field in (
            "id", "type", "title", "fields", "scene", "duration", "aspect", "frame", "end",
        )}
        result["reference_images"] = node.get("reference_images", [])
        return result

    references = references_for(shot, context)
    active_costumes = shot.get("character_costumes", {})
    costumes = {
        node["id"]: [variant for variant in node.get("costumes", [])
                     if variant["id"] == active_costumes.get(node["id"])]
        for node in context if node["type"] == "character"
    }
    data = dict(shot=upstream(shot), context=[upstream(node) for node in context], links=links,
                costumes=costumes, aspect=shot.get("aspect") or doc["aspect"],
                approvals=sorted(references.intersection(doc.get("approvals", []))))
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()
