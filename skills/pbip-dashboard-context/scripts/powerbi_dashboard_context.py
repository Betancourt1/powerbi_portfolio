from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


SOURCE_KIND_RE = re.compile(r"source\s*=\s*([A-Za-z][A-Za-z0-9_.]*)\(", re.IGNORECASE)
QUOTED_TABLE_RE = re.compile(r'(?:FROM|JOIN)\s+""([^"]+)""\.""([^"]+)""', re.IGNORECASE)
BRACKET_TABLE_RE = re.compile(r"(?:FROM|JOIN)\s+\[([^\]]+)\]\.\[([^\]]+)\]", re.IGNORECASE)
TABLE_FIELD_DEP_RE = re.compile(r"(?:'([^']+)'|(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*))\[([^\]]+)\]")
UNQUALIFIED_MEASURE_RE = re.compile(r"\[([^\]]+)\]")
QUERY_REF_AGG_RE = re.compile(r"^[A-Za-z]+\((.+)\)$")


def build_dashboard_context(
    project_path: str | Path,
    root: str | Path | None = None,
    include_lineage: bool = False,
) -> dict[str, Any]:
    root_path = Path(root).resolve() if root else Path.cwd().resolve()
    pbip_path = _resolve_pbip_path(Path(project_path), root_path)
    project_dir = pbip_path.parent
    reference_root = project_dir.resolve()
    pbip = _read_json(pbip_path)

    report_path = _resolve_report_path(pbip, project_dir)
    report_definition_path = report_path / "definition.pbir"
    report_definition = _read_json(report_definition_path)
    semantic_model_path, connection_mode, connection = _resolve_semantic_model(
        report_definition, report_path
    )

    semantic_context = _build_semantic_model_context(semantic_model_path, reference_root)
    report_context = _build_report_context(report_path, semantic_context, reference_root)

    lineage = _build_lineage(report_context["pages"], semantic_context)
    return {
        "schema_version": 1,
        "dashboard": {
            "name": pbip_path.stem,
            "workspace_area": _workspace_area(pbip_path, root_path),
            "path_root": _rel(reference_root, root_path),
            "pbip_path": _rel(pbip_path, reference_root),
            "report_path": _rel(report_path, reference_root),
            "semantic_model_path": _rel(semantic_model_path, reference_root)
            if semantic_model_path
            else None,
            "connection_mode": connection_mode,
            "connection": connection,
            "source_refs": {
                "pbip": _rel(pbip_path, reference_root),
                "report_definition": _rel(report_definition_path, reference_root),
                "semantic_definition": _rel(
                    semantic_model_path / "definition.pbism", reference_root
                )
                if semantic_model_path
                else None,
            },
            "summary": _build_dashboard_summary(report_context, semantic_context),
        },
        "report": report_context["report"],
        "semantic_model": _public_semantic_model_context(semantic_context),
        "pages": report_context["pages"],
        "lineage": lineage if include_lineage else _build_lineage_summary(lineage),
        "quality": _build_quality(report_context, semantic_context),
    }


def build_dashboard_tree_map(context: dict[str, Any]) -> dict[str, Any]:
    tree: dict[str, dict[str, Any]] = {}
    dashboard = context["dashboard"]
    report = context["report"]
    semantic_model = context["semantic_model"]
    pages = context["pages"]

    def add(
        node_id: str,
        node_type: str,
        label: str | None,
        *,
        summary: dict[str, Any] | None = None,
        source_refs: list[str] | None = None,
        children: list[str] | None = None,
    ) -> None:
        node: dict[str, Any] = {
            "type": node_type,
            "label": label,
        }
        if summary:
            node["summary"] = summary
        if source_refs:
            node["source_refs"] = source_refs
        if children:
            node["children"] = children
        tree[node_id] = node

    report_children = ["report/settings", "report/assets", "report/bookmarks"]
    semantic_children = ["semantic_model/tables"]
    if semantic_model.get("relationships"):
        semantic_children.append("semantic_model/relationships")
    page_children = [_page_node_id(page) for page in pages]

    add(
        "dashboard",
        "dashboard",
        dashboard.get("name"),
        summary=dashboard.get("summary"),
        source_refs=_source_refs_from_dict(dashboard.get("source_refs", {})),
        children=["report", "semantic_model", "pages", "lineage", "quality"],
    )
    add(
        "report",
        "report",
        report.get("name"),
        summary=report.get("counts"),
        source_refs=_source_refs_from_dict(report.get("source_refs", {})),
        children=report_children,
    )
    add("report/settings", "settings", "Report settings")
    add("report/assets", "assets_collection", "Report assets", summary={"assets": len(report.get("assets", []))})
    add(
        "report/bookmarks",
        "bookmarks_collection",
        "Report bookmarks",
        summary={"bookmarks": len(report.get("bookmarks", []))},
        source_refs=[bookmark["source_ref"] for bookmark in report.get("bookmarks", []) if bookmark.get("source_ref")],
    )

    add(
        "semantic_model",
        "semantic_model",
        semantic_model.get("name"),
        summary={
            "tables": len(semantic_model.get("tables", [])),
            "relationships": len(semantic_model.get("relationships", [])),
            "measures": sum(len(table.get("measures", [])) for table in semantic_model.get("tables", [])),
        },
        source_refs=_source_refs_from_dict(semantic_model.get("source_refs", {})),
        children=semantic_children,
    )
    table_children = [_table_node_id(table) for table in semantic_model.get("tables", [])]
    add(
        "semantic_model/tables",
        "tables_collection",
        "Tables",
        summary={"tables": len(table_children)},
        children=table_children,
    )
    for table in semantic_model.get("tables", []):
        table_id = _table_node_id(table)
        table_source = table.get("source_ref")
        add(
            table_id,
            "table",
            table.get("name"),
            summary=table.get("counts"),
            source_refs=[table_source] if table_source else None,
            children=[
                f"{table_id}/columns",
                f"{table_id}/measures",
                f"{table_id}/partitions",
            ],
        )
        add(
            f"{table_id}/columns",
            "columns_collection",
            f"{table.get('name')} columns",
            summary={"columns": len(table.get("columns", []))},
            source_refs=[table_source] if table_source else None,
        )
        add(
            f"{table_id}/measures",
            "measures_collection",
            f"{table.get('name')} measures",
            summary={"measures": len(table.get("measures", []))},
            source_refs=[table_source] if table_source else None,
        )
        add(
            f"{table_id}/partitions",
            "partitions_collection",
            f"{table.get('name')} partitions",
            summary={"partitions": len(table.get("partitions", []))},
            source_refs=[table_source] if table_source else None,
        )
    if semantic_model.get("relationships"):
        add(
            "semantic_model/relationships",
            "relationships_collection",
            "Relationships",
            summary={"relationships": len(semantic_model.get("relationships", []))},
            source_refs=_source_refs_from_items(semantic_model.get("relationships", [])),
        )

    add(
        "pages",
        "pages_collection",
        "Pages",
        summary={"pages": len(pages)},
        children=page_children,
    )
    for page in pages:
        page_id = _page_node_id(page)
        visual_children = [f"{page_id}/visuals/{_node_segment(visual['id'])}" for visual in page.get("visuals", [])]
        group_children = [f"{page_id}/groups/{_node_segment(group['id'])}" for group in page.get("groups", [])]
        children = []
        if group_children:
            children.append(f"{page_id}/groups")
        children.extend(visual_children)
        add(
            page_id,
            "page",
            page.get("display_name") or page.get("name"),
            summary={
                "visuals": len(page.get("visuals", [])),
                "groups": len(page.get("groups", [])),
                "filters": len(page.get("filters", [])),
            },
            source_refs=[page["source_ref"]] if page.get("source_ref") else None,
            children=children,
        )
        if group_children:
            add(
                f"{page_id}/groups",
                "groups_collection",
                f"{page.get('display_name') or page.get('name')} groups",
                summary={"groups": len(group_children)},
                children=group_children,
            )
            for group in page.get("groups", []):
                add(
                    f"{page_id}/groups/{_node_segment(group['id'])}",
                    "group",
                    group.get("display_name") or group.get("id"),
                    summary={"children": len(group.get("children", []))},
                    source_refs=[group["source_ref"]] if group.get("source_ref") else None,
                )
        for visual in page.get("visuals", []):
            deps = visual.get("semantic_dependencies", {})
            add(
                f"{page_id}/visuals/{_node_segment(visual['id'])}",
                "visual",
                visual.get("title") or visual.get("type") or visual.get("id"),
                summary={
                    "visual_type": visual.get("type"),
                    "measures": deps.get("measures", []),
                    "columns": deps.get("columns", []),
                    "unresolved": len(deps.get("unresolved", [])),
                },
                source_refs=[visual["source_ref"]] if visual.get("source_ref") else None,
            )

    add("lineage", "lineage", "Lineage", summary=_lineage_counts(context.get("lineage", {})))
    add("quality", "quality", "Extraction quality", summary=_quality_summary(context.get("quality", {})))

    return {
        "schema_version": 2,
        "dashboard": {
            "name": dashboard.get("name"),
            "workspace_area": dashboard.get("workspace_area"),
            "path_root": dashboard.get("path_root"),
            "root_node": "dashboard",
        },
        "tree": tree,
    }


def build_dashboard_node(context: dict[str, Any], node_id: str) -> dict[str, Any]:
    tree_map = build_dashboard_tree_map(context)
    if node_id not in tree_map["tree"]:
        raise KeyError(f"Unknown dashboard context node: {node_id}")

    tree_node = tree_map["tree"][node_id]
    node: dict[str, Any] = {
        "id": node_id,
        "type": tree_node["type"],
        "label": tree_node.get("label"),
        "parent": _parent_node_id(node_id),
    }
    if "source_refs" in tree_node:
        node["source_refs"] = tree_node["source_refs"]
    if "children" in tree_node:
        node["children"] = tree_node["children"]
    if "summary" in tree_node:
        node["summary"] = tree_node["summary"]

    detail = _node_detail(context, node_id, tree_node["type"])
    if detail is not None:
        if tree_node["type"].endswith("_collection"):
            node["items"] = detail
        else:
            node["detail"] = detail

    return {
        "schema_version": 2,
        "dashboard": tree_map["dashboard"],
        "node": node,
    }


def dump_yaml(data: Any) -> str:
    try:
        import yaml  # type: ignore

        class NoAliasDumper(yaml.SafeDumper):
            def ignore_aliases(self, data: Any) -> bool:
                return True

        return yaml.dump(
            data,
            Dumper=NoAliasDumper,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        )
    except Exception:
        return _fallback_yaml(data)


def write_stdout(text: str, stream: Any = None) -> None:
    stream = stream or sys.stdout
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        return
    try:
        stream.write(text)
    except UnicodeEncodeError:
        raise


def _resolve_pbip_path(project_path: Path, root: Path) -> Path:
    candidate = project_path if project_path.is_absolute() else root / project_path
    if candidate.is_file() and candidate.suffix.lower() == ".pbip":
        return candidate.resolve()
    if candidate.is_dir():
        matches = sorted(candidate.glob("*.pbip"))
        if len(matches) == 1:
            return matches[0].resolve()
        if not matches:
            raise FileNotFoundError(f"No .pbip found under {candidate}")
        raise ValueError(f"More than one .pbip found under {candidate}")
    raise FileNotFoundError(f"PBIP path not found: {candidate}")


def _resolve_report_path(pbip: dict[str, Any], project_dir: Path) -> Path:
    for artifact in pbip.get("artifacts", []):
        report = artifact.get("report")
        if isinstance(report, dict) and report.get("path"):
            return (project_dir / report["path"]).resolve()
    reports = sorted(project_dir.glob("*.Report"))
    if len(reports) == 1:
        return reports[0].resolve()
    raise ValueError(f"Could not resolve report path for {project_dir}")


def _resolve_semantic_model(
    report_definition: dict[str, Any], report_path: Path
) -> tuple[Path | None, str, dict[str, Any] | None]:
    dataset_ref = report_definition.get("datasetReference", {})
    if "byPath" in dataset_ref:
        path = dataset_ref["byPath"].get("path")
        semantic_path = (report_path / path).resolve() if path else None
        return semantic_path, "byPath", {"path": path}
    if "byConnection" in dataset_ref:
        connection_string = dataset_ref["byConnection"].get("connectionString", "")
        return None, "byConnection", _summarize_connection_string(connection_string)
    return None, "unknown", None


def _build_semantic_model_context(
    semantic_model_path: Path | None, root: Path
) -> dict[str, Any]:
    if not semantic_model_path:
        return {
            "name": None,
            "culture": None,
            "compatibility_level": None,
            "source_refs": {},
            "data_sources": [],
            "tables": [],
            "relationships": [],
            "measures_index": {},
            "columns_index": {},
            "extraction_warnings": ["Semantic model is remote or unavailable locally."],
        }

    definition = semantic_model_path / "definition"
    model_tmdl = definition / "model.tmdl"
    database_tmdl = definition / "database.tmdl"
    model_text = _read_text(model_tmdl)
    database_text = _read_text(database_tmdl)

    tables = []
    measures_index: dict[str, dict[str, Any]] = {}
    columns_index: dict[str, dict[str, Any]] = {}
    data_sources = Counter()

    for table_file in sorted((definition / "tables").glob("*.tmdl")):
        table = _parse_table_tmdl(table_file, root)
        tables.append(table)
        for column in table["columns"]:
            columns_index[f"{table['name']}.{column['name']}"] = {
                "table": table["name"],
                "column": column["name"],
                "source_ref": column["source_ref"],
            }
        for measure in table["measures"]:
            measures_index[f"{table['name']}.{measure['name']}"] = {
                "table": table["name"],
                "measure": measure["name"],
                "source_ref": measure["source_ref"],
            }
        for partition in table["partitions"]:
            if partition.get("source_kind"):
                data_sources[partition["source_kind"]] += 1

    return {
        "name": semantic_model_path.name.removesuffix(".SemanticModel"),
        "culture": _extract_tmdl_property(model_text, "culture"),
        "source_query_culture": _extract_tmdl_property(model_text, "sourceQueryCulture"),
        "compatibility_level": _extract_int_property(database_text, "compatibilityLevel"),
        "source_refs": {
            "definition": _rel(semantic_model_path / "definition.pbism", root),
            "database": _rel(database_tmdl, root),
            "model": _rel(model_tmdl, root),
            "relationships": _rel(definition / "relationships.tmdl", root)
            if (definition / "relationships.tmdl").exists()
            else None,
        },
        "data_sources": [
            {"kind": kind, "partition_count": count}
            for kind, count in sorted(data_sources.items())
        ],
        "tables": tables,
        "relationships": _parse_relationships(definition / "relationships.tmdl", root),
        "measures_index": measures_index,
        "columns_index": columns_index,
        "extraction_warnings": [],
    }


def _parse_table_tmdl(path: Path, root: Path) -> dict[str, Any]:
    text = _read_text(path)
    lines = text.splitlines()
    table_name = _parse_declaration_name(lines[0], "table") if lines else path.stem
    columns: list[dict[str, Any]] = []
    measures: list[dict[str, Any]] = []
    partitions: list[dict[str, Any]] = []

    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("column "):
            block, index = _collect_block(lines, index)
            columns.append(_parse_column_block(block, table_name, path, root))
            continue
        if stripped.startswith("measure "):
            block, index = _collect_block(lines, index)
            measures.append(_parse_measure_block(block, table_name, path, root))
            continue
        if stripped.startswith("partition "):
            block, index = _collect_block(lines, index)
            partitions.append(_parse_partition_block(block, path, root))
            continue
        index += 1

    return {
        "name": table_name,
        "kind": _infer_table_kind(table_name, partitions),
        "source_ref": _rel(path, root),
        "counts": {
            "columns": len(columns),
            "measures": len(measures),
            "partitions": len(partitions),
        },
        "columns": columns,
        "measures": measures,
        "partitions": partitions,
    }


def _collect_block(lines: list[str], start: int) -> tuple[list[str], int]:
    block = [lines[start]]
    index = start + 1
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith(("column ", "measure ", "partition ", "hierarchy ")):
            break
        block.append(lines[index])
        index += 1
    return block, index


def _parse_column_block(
    block: list[str], table_name: str, path: Path, root: Path
) -> dict[str, Any]:
    first = block[0].strip()
    name = _parse_declaration_name(first, "column")
    expression_preview = _extract_inline_or_multiline_expression(block)
    return {
        "name": name,
        "data_type": _block_property(block, "dataType"),
        "source_column": _block_property(block, "sourceColumn"),
        "summarize_by": _block_property(block, "summarizeBy"),
        "format_string": _block_property(block, "formatString"),
        "is_hidden": _block_has_line(block, "isHidden"),
        "is_calculated": "=" in first,
        "expression_preview": expression_preview,
        "source_ref": _rel(path, root),
    }


def _parse_measure_block(
    block: list[str], table_name: str, path: Path, root: Path
) -> dict[str, Any]:
    first = block[0].strip()
    name = _parse_declaration_name(first, "measure")
    expression_preview = _extract_inline_or_multiline_expression(block)
    dependencies = _extract_dax_dependencies(expression_preview or "", default_table=table_name)
    return {
        "name": name,
        "format_string": _block_property(block, "formatString"),
        "display_folder": _block_property(block, "displayFolder"),
        "expression_preview": expression_preview,
        "dependencies": dependencies,
        "source_ref": _rel(path, root),
    }


def _parse_partition_block(block: list[str], path: Path, root: Path) -> dict[str, Any]:
    first = block[0].strip()
    name = _parse_declaration_name(first, "partition")
    full_text = "\n".join(block)
    source_kind = None
    source_match = SOURCE_KIND_RE.search(full_text)
    if source_match:
        source_kind = source_match.group(1)
    return {
        "name": name,
        "mode": _block_property(block, "mode"),
        "source_kind": source_kind,
        "source_tables": _extract_source_tables(full_text),
        "source_ref": _rel(path, root),
    }


def _parse_relationships(path: Path, root: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = _read_text(path).splitlines()
    relationships = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("relationship "):
            block, index = _collect_relationship_block(lines, index)
            relationships.append(
                {
                    "name": stripped.removeprefix("relationship ").strip(),
                    "from_column": _block_property(block, "fromColumn"),
                    "to_column": _block_property(block, "toColumn"),
                    "cross_filter_direction": _block_property(block, "crossFilteringBehavior"),
                    "is_active": _block_property(block, "isActive"),
                    "source_ref": _rel(path, root),
                }
            )
            continue
        index += 1
    return relationships


def _collect_relationship_block(lines: list[str], start: int) -> tuple[list[str], int]:
    block = [lines[start]]
    index = start + 1
    while index < len(lines):
        if lines[index].strip().startswith("relationship "):
            break
        block.append(lines[index])
        index += 1
    return block, index


def _build_report_context(
    report_path: Path, semantic_context: dict[str, Any], root: Path
) -> dict[str, Any]:
    definition = report_path / "definition"
    report_json_path = definition / "report.json"
    report_json = _read_json(report_json_path) if report_json_path.exists() else {}
    pages_metadata_path = definition / "pages" / "pages.json"
    pages_metadata = _read_json(pages_metadata_path) if pages_metadata_path.exists() else {}
    page_order = pages_metadata.get("pageOrder", [])
    page_dirs = _ordered_page_dirs(definition / "pages", page_order)
    pages = [
        _parse_page(page_dir, semantic_context, root, ordinal)
        for ordinal, page_dir in enumerate(page_dirs, start=1)
    ]
    return {
        "report": {
            "name": report_path.name.removesuffix(".Report"),
            "source_refs": {
                "report_json": _rel(report_json_path, root) if report_json_path.exists() else None,
                "pages_json": _rel(pages_metadata_path, root)
                if pages_metadata_path.exists()
                else None,
            },
            "theme": _extract_theme(report_json),
            "settings": _compact_dict(report_json.get("settings", {})),
            "assets": _extract_assets(report_json),
            "bookmarks": _parse_bookmarks(definition / "bookmarks", root),
            "counts": {
                "pages": len(pages),
                "visuals": sum(len(page["visuals"]) for page in pages),
                "groups": sum(len(page["groups"]) for page in pages),
            },
        },
        "pages": pages,
        "extraction_warnings": [],
    }


def _parse_page(
    page_dir: Path, semantic_context: dict[str, Any], root: Path, ordinal: int
) -> dict[str, Any]:
    page_json_path = page_dir / "page.json"
    page_json = _read_json(page_json_path)
    visual_paths = sorted((page_dir / "visuals").glob("*/visual.json"))
    visuals = [
        _parse_visual(visual_path, semantic_context, root)
        for visual_path in visual_paths
    ]
    groups = [
        {
            "id": visual["id"],
            "display_name": visual.get("group_display_name"),
            "parent_group": visual.get("parent_group"),
            "children": sorted(
                child["id"] for child in visuals if child.get("parent_group") == visual["id"]
            ),
            "source_ref": visual["source_ref"],
        }
        for visual in visuals
        if visual.get("is_group")
    ]
    return {
        "name": page_json.get("name", page_dir.name),
        "display_name": page_json.get("displayName"),
        "ordinal": ordinal,
        "source_ref": _rel(page_json_path, root),
        "layout": {
            "width": page_json.get("width"),
            "height": page_json.get("height"),
            "display_option": page_json.get("displayOption"),
        },
        "filters": _extract_filters(page_json.get("filterConfig", {})),
        "groups": groups,
        "visuals": [_strip_group_internal_fields(visual) for visual in visuals],
    }


def _parse_visual(
    visual_path: Path, semantic_context: dict[str, Any], root: Path
) -> dict[str, Any]:
    visual_json = _read_json(visual_path)
    visual = visual_json.get("visual", {})
    query_refs = sorted(set(_find_query_refs(visual)))
    dependencies = _classify_query_refs(
        query_refs,
        semantic_context.get("measures_index", {}),
        semantic_context.get("columns_index", {}),
    )
    visual_type = visual.get("visualType") or "group"
    return {
        "id": visual_json.get("name", visual_path.parent.name),
        "name": visual_json.get("name", visual_path.parent.name),
        "title": _extract_visual_title(visual),
        "type": visual_type,
        "is_group": "visualGroup" in visual_json,
        "group_display_name": visual_json.get("visualGroup", {}).get("displayName"),
        "parent_group": visual_json.get("parentGroupName"),
        "position": visual_json.get("position", {}),
        "query_refs": query_refs,
        "semantic_dependencies": dependencies,
        "filters": _extract_filters(visual.get("filterConfig", {})),
        "source_ref": _rel(visual_path, root),
    }


def _build_lineage(
    pages: list[dict[str, Any]], semantic_context: dict[str, Any]
) -> dict[str, Any]:
    measure_usage: dict[str, list[str]] = defaultdict(list)
    column_usage: dict[str, list[str]] = defaultdict(list)
    table_usage: dict[str, set[str]] = defaultdict(set)
    for page in pages:
        page_name = page.get("display_name") or page.get("name")
        for visual in page["visuals"]:
            visual_ref = f"{page_name}/{visual['id']}"
            deps = visual["semantic_dependencies"]
            for measure in deps["measures"]:
                measure_usage[measure].append(visual_ref)
                table_usage[measure.split(".", 1)[0]].add(page_name)
            for column in deps["columns"]:
                column_usage[column].append(visual_ref)
                table_usage[column.split(".", 1)[0]].add(page_name)
    return {
        "measures_to_visuals": [
            {"measure": measure, "visuals": refs}
            for measure, refs in sorted(measure_usage.items())
        ],
        "columns_to_visuals": [
            {"column": column, "visuals": refs}
            for column, refs in sorted(column_usage.items())
        ],
        "tables_to_pages": [
            {"table": table, "pages": sorted(page_names)}
            for table, page_names in sorted(table_usage.items())
        ],
        "native_queries_to_tables": [
            {
                "table": table["name"],
                "partitions": [
                    {
                        "name": partition["name"],
                        "source_kind": partition["source_kind"],
                        "source_tables": partition["source_tables"],
                        "source_ref": partition["source_ref"],
                    }
                    for partition in table["partitions"]
                    if partition.get("source_kind") or partition.get("source_tables")
                ],
            }
            for table in semantic_context.get("tables", [])
            if any(
                partition.get("source_kind") or partition.get("source_tables")
                for partition in table["partitions"]
            )
        ],
    }


def _build_lineage_summary(lineage: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": "summary",
        "note": "Run with --include-lineage to include full reverse visual usage.",
        "measures_used": len(lineage["measures_to_visuals"]),
        "columns_used": len(lineage["columns_to_visuals"]),
        "tables_used": len(lineage["tables_to_pages"]),
        "native_query_tables": len(lineage["native_queries_to_tables"]),
        "top_measures_by_visual_count": [
            {"measure": item["measure"], "visual_count": len(item["visuals"])}
            for item in sorted(
                lineage["measures_to_visuals"],
                key=lambda entry: len(entry["visuals"]),
                reverse=True,
            )[:20]
        ],
        "tables_to_pages": lineage["tables_to_pages"],
    }


def _public_semantic_model_context(
    semantic_context: dict[str, Any]
) -> dict[str, Any]:
    return {
        key: value
        for key, value in semantic_context.items()
        if key not in {"measures_index", "columns_index"}
    }


def _build_dashboard_summary(
    report_context: dict[str, Any], semantic_context: dict[str, Any]
) -> dict[str, Any]:
    visual_types = Counter()
    for page in report_context["pages"]:
        visual_types.update(visual["type"] for visual in page["visuals"])
    return {
        "pages": len(report_context["pages"]),
        "visuals": sum(len(page["visuals"]) for page in report_context["pages"]),
        "visual_types": [
            {"type": visual_type, "count": count}
            for visual_type, count in visual_types.most_common()
        ],
        "tables": len(semantic_context.get("tables", [])),
        "measures": sum(
            len(table.get("measures", [])) for table in semantic_context.get("tables", [])
        ),
        "relationships": len(semantic_context.get("relationships", [])),
    }


def _build_quality(
    report_context: dict[str, Any], semantic_context: dict[str, Any]
) -> dict[str, Any]:
    unresolved = []
    for page in report_context["pages"]:
        for visual in page["visuals"]:
            deps = visual["semantic_dependencies"]
            for ref in deps["unresolved"]:
                unresolved.append(
                    {
                        "page": page.get("display_name") or page.get("name"),
                        "visual": visual["id"],
                        "query_ref": ref,
                        "source_ref": visual["source_ref"],
                    }
                )
    return {
        "extraction_warnings": report_context.get("extraction_warnings", [])
        + semantic_context.get("extraction_warnings", []),
        "unresolved_references": unresolved,
        "confidence": {
            "model": "high" if semantic_context.get("tables") else "low",
            "report_layout": "high",
            "visual_semantics": "medium",
        },
    }


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(_read_text(path))


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    raw = path.read_bytes()
    encodings = ["utf-8-sig", "cp1252"]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.insert(0, "utf-16")
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _workspace_area(pbip_path: Path, root: Path) -> str | None:
    try:
        return pbip_path.resolve().relative_to(root.resolve()).parts[0]
    except (ValueError, IndexError):
        return None


def _summarize_connection_string(connection_string: str) -> dict[str, Any]:
    parts = {}
    for item in connection_string.split(";"):
        if "=" in item:
            key, value = item.split("=", 1)
            parts[key.strip().lower()] = value.strip().strip('"')
    return {
        "data_source": parts.get("data source"),
        "initial_catalog": parts.get("initial catalog"),
        "semantic_model_id": parts.get("semanticmodelid"),
        "access_mode": parts.get("access mode"),
    }


def _extract_tmdl_property(text: str, key: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(key)}:\s*(.+?)\s*$", text, re.MULTILINE)
    return _clean_value(match.group(1)) if match else None


def _extract_int_property(text: str, key: str) -> int | None:
    value = _extract_tmdl_property(text, key)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _parse_declaration_name(line: str, keyword: str) -> str:
    rest = line.strip().removeprefix(keyword).strip()
    if "=" in rest:
        rest = rest.split("=", 1)[0].strip()
    if rest.startswith("'"):
        end = rest.find("'", 1)
        if end != -1:
            return rest[1:end]
    return rest.split()[0] if rest else ""


def _block_property(block: list[str], key: str) -> str | None:
    for line in block:
        stripped = line.strip()
        if stripped.startswith(f"{key}:"):
            return _clean_value(stripped.split(":", 1)[1])
    return None


def _block_has_line(block: list[str], key: str) -> bool:
    return any(line.strip() == key or line.strip().startswith(f"{key}:") for line in block)


def _clean_value(value: str) -> str:
    return value.strip().strip("'").strip('"')


def _extract_inline_or_multiline_expression(block: list[str]) -> str | None:
    first = block[0].strip()
    fragments = []
    if "=" in first:
        inline = first.split("=", 1)[1].strip()
        if inline:
            fragments.append(inline)
    for line in block[1:]:
        stripped = line.strip()
        if not stripped or ":" in stripped or stripped.startswith("annotation "):
            continue
        fragments.append(stripped)
        if len(" ".join(fragments)) > 160:
            break
    if not fragments:
        return None
    return _truncate(" ".join(fragments), 200)


def _extract_dax_dependencies(expression: str, default_table: str | None = None) -> dict[str, list[str]]:
    deps = {"tables": set(), "columns": set(), "measures": set()}
    searchable = _strip_dax_string_literals(expression.replace("```", " "))
    for quoted_table, unquoted_table, field in TABLE_FIELD_DEP_RE.findall(searchable):
        clean_table = (quoted_table or unquoted_table).strip("' ")
        clean_field = field.strip("' ")
        deps["tables"].add(clean_table)
        deps["columns"].add(f"{clean_table}.{clean_field}")
    without_table_fields = TABLE_FIELD_DEP_RE.sub(" ", searchable)
    for measure in UNQUALIFIED_MEASURE_RE.findall(without_table_fields):
        if default_table:
            deps["measures"].add(f"{default_table}.{measure.strip()}")
        else:
            deps["measures"].add(measure.strip())
    return {key: sorted(values) for key, values in deps.items()}


def _extract_source_tables(text: str) -> list[str]:
    text = (
        text.replace("#(lf)", " ")
        .replace("#(cr)", " ")
        .replace("#(tab)", " ")
    )
    found = set()
    for schema, table in QUOTED_TABLE_RE.findall(text):
        found.add(f"{schema}.{table}")
    for schema, table in BRACKET_TABLE_RE.findall(text):
        found.add(f"{schema}.{table}")
    return sorted(found)


def _strip_dax_string_literals(expression: str) -> str:
    return re.sub(r'"(?:""|[^"])*"', '""', expression)


def _infer_table_kind(table_name: str, partitions: list[dict[str, Any]]) -> str:
    if table_name.startswith("LocalDateTable_"):
        return "local_date_table"
    if any(partition.get("mode") for partition in partitions):
        return "physical"
    return "calculated_or_metadata"


def _ordered_page_dirs(pages_root: Path, page_order: list[str]) -> list[Path]:
    existing = {path.name: path for path in pages_root.iterdir() if path.is_dir()}
    ordered = [existing[name] for name in page_order if name in existing]
    ordered.extend(path for name, path in sorted(existing.items()) if name not in page_order)
    return ordered


def _extract_theme(report_json: dict[str, Any]) -> dict[str, Any]:
    theme_collection = report_json.get("themeCollection", {})
    custom = theme_collection.get("customTheme") or {}
    base = theme_collection.get("baseTheme") or {}
    return {
        "custom_theme": custom.get("name"),
        "base_theme": base.get("name"),
    }


def _extract_assets(report_json: dict[str, Any]) -> list[dict[str, Any]]:
    assets = []
    for package in report_json.get("resourcePackages", []):
        for item in package.get("items", []):
            assets.append(
                {
                    "package": package.get("name"),
                    "name": item.get("name"),
                    "path": item.get("path"),
                    "type": item.get("type"),
                }
            )
    return assets


def _parse_bookmarks(bookmarks_dir: Path, root: Path) -> list[dict[str, Any]]:
    if not bookmarks_dir.exists():
        return []
    bookmarks = []
    for path in sorted(bookmarks_dir.glob("*.bookmark.json")):
        data = _read_json(path)
        bookmarks.append(
            {
                "name": data.get("name") or data.get("displayName") or path.stem,
                "display_name": data.get("displayName"),
                "source_ref": _rel(path, root),
            }
        )
    return bookmarks


def _extract_filters(filter_config: dict[str, Any]) -> list[dict[str, Any]]:
    filters = []
    for item in filter_config.get("filters", []) if isinstance(filter_config, dict) else []:
        filters.append(
            {
                "name": item.get("name"),
                "type": item.get("type"),
                "field": _field_to_ref(item.get("field")),
                "is_locked": item.get("isLockedInViewMode"),
            }
        )
    return filters


def _find_query_refs(value: Any) -> list[str]:
    refs = []
    if isinstance(value, dict):
        query_ref = value.get("queryRef")
        metadata = value.get("metadata")
        if isinstance(query_ref, str):
            refs.append(query_ref)
        if isinstance(metadata, str):
            refs.append(metadata)
        for child in value.values():
            refs.extend(_find_query_refs(child))
    elif isinstance(value, list):
        for child in value:
            refs.extend(_find_query_refs(child))
    return refs


def _classify_query_refs(
    query_refs: list[str],
    measures_index: dict[str, dict[str, Any]],
    columns_index: dict[str, dict[str, Any]],
) -> dict[str, list[str]]:
    measures = set()
    columns = set()
    tables = set()
    unresolved = set()
    for ref in query_refs:
        normalized = _normalize_query_ref(ref)
        if normalized in measures_index:
            measures.add(normalized)
            tables.add(normalized.split(".", 1)[0])
        elif normalized in columns_index:
            columns.add(normalized)
            tables.add(normalized.split(".", 1)[0])
        elif "." in normalized:
            table = normalized.split(".", 1)[0]
            tables.add(table)
            unresolved.add(ref)
        else:
            unresolved.add(ref)
    return {
        "tables": sorted(tables),
        "columns": sorted(columns),
        "measures": sorted(measures),
        "unresolved": sorted(unresolved),
    }


def _normalize_query_ref(query_ref: str) -> str:
    query_ref = query_ref.strip()
    agg_match = QUERY_REF_AGG_RE.match(query_ref)
    if agg_match:
        query_ref = agg_match.group(1).strip()
    return query_ref.strip("'")


def _field_to_ref(field: Any) -> str | None:
    if not isinstance(field, dict):
        return None
    if "Column" in field:
        column = field["Column"]
        entity = (
            column.get("Expression", {})
            .get("SourceRef", {})
            .get("Entity")
        )
        property_name = column.get("Property")
        if entity and property_name:
            return f"{entity}.{property_name}"
    if "Measure" in field:
        measure = field["Measure"]
        entity = (
            measure.get("Expression", {})
            .get("SourceRef", {})
            .get("Entity")
        )
        property_name = measure.get("Property")
        if entity and property_name:
            return f"{entity}.{property_name}"
    return None


def _extract_visual_title(visual: dict[str, Any]) -> str | None:
    title_objects = visual.get("objects", {}).get("title", [])
    for item in title_objects:
        expr = (
            item.get("properties", {})
            .get("text", {})
            .get("expr", {})
            .get("Literal", {})
            .get("Value")
        )
        if isinstance(expr, str):
            return _clean_value(expr)
    return None


def _strip_group_internal_fields(visual: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in visual.items()
        if key not in {"is_group", "group_display_name"}
    }


def _compact_dict(value: dict[str, Any]) -> dict[str, Any]:
    return {key: value[key] for key in sorted(value) if isinstance(value[key], (str, int, float, bool))}


def _truncate(value: str, max_length: int) -> str:
    if len(value) <= max_length:
        return value
    return value[: max_length - 3].rstrip() + "..."


def _source_refs_from_dict(source_refs: dict[str, Any]) -> list[str]:
    return [value for value in source_refs.values() if isinstance(value, str) and value]


def _source_refs_from_items(items: list[dict[str, Any]]) -> list[str]:
    refs = []
    for item in items:
        source_ref = item.get("source_ref")
        if source_ref and source_ref not in refs:
            refs.append(source_ref)
    return refs


def _node_segment(value: Any) -> str:
    return str(value).replace("/", "%2F").replace("\\", "%5C")


def _page_node_id(page: dict[str, Any]) -> str:
    return f"pages/{_node_segment(page.get('name'))}"


def _table_node_id(table: dict[str, Any]) -> str:
    return f"semantic_model/tables/{_node_segment(table.get('name'))}"


def _parent_node_id(node_id: str) -> str | None:
    if "/" not in node_id:
        return None
    return node_id.rsplit("/", 1)[0]


def _lineage_counts(lineage: dict[str, Any]) -> dict[str, Any]:
    if lineage.get("mode") == "summary":
        return {
            "measures_used": lineage.get("measures_used", 0),
            "columns_used": lineage.get("columns_used", 0),
            "tables_used": lineage.get("tables_used", 0),
            "native_query_tables": lineage.get("native_query_tables", 0),
        }
    return {
        "measures_used": len(lineage.get("measures_to_visuals", [])),
        "columns_used": len(lineage.get("columns_to_visuals", [])),
        "tables_used": len(lineage.get("tables_to_pages", [])),
        "native_query_tables": len(lineage.get("native_queries_to_tables", [])),
    }


def _quality_summary(quality: dict[str, Any]) -> dict[str, Any]:
    return {
        "warnings": len(quality.get("extraction_warnings", [])),
        "unresolved_references": len(quality.get("unresolved_references", [])),
        "confidence": quality.get("confidence", {}),
    }


def _node_detail(
    context: dict[str, Any], node_id: str, node_type: str
) -> Any:
    if node_id == "dashboard":
        return context["dashboard"]
    if node_id == "report":
        return context["report"]
    if node_id == "report/settings":
        return context["report"].get("settings", {})
    if node_id == "report/assets":
        return context["report"].get("assets", [])
    if node_id == "report/bookmarks":
        return context["report"].get("bookmarks", [])
    if node_id == "semantic_model":
        return {
            key: value
            for key, value in context["semantic_model"].items()
            if key not in {"tables"}
        }
    if node_id == "semantic_model/tables":
        return [
            {
                "name": table.get("name"),
                "kind": table.get("kind"),
                "counts": table.get("counts"),
                "source_ref": table.get("source_ref"),
                "node_id": _table_node_id(table),
            }
            for table in context["semantic_model"].get("tables", [])
        ]
    if node_id == "semantic_model/relationships":
        return context["semantic_model"].get("relationships", [])
    if node_id == "pages":
        return [
            {
                "name": page.get("name"),
                "display_name": page.get("display_name"),
                "source_ref": page.get("source_ref"),
                "node_id": _page_node_id(page),
            }
            for page in context.get("pages", [])
        ]
    if node_id == "lineage":
        return context.get("lineage", {})
    if node_id == "quality":
        return context.get("quality", {})

    table = _find_table_by_node_id(context, node_id)
    if table:
        table_id = _table_node_id(table)
        if node_id == table_id:
            return {
                key: value
                for key, value in table.items()
                if key not in {"columns", "measures", "partitions"}
            }
        if node_id == f"{table_id}/columns":
            return table.get("columns", [])
        if node_id == f"{table_id}/measures":
            return table.get("measures", [])
        if node_id == f"{table_id}/partitions":
            return table.get("partitions", [])

    page = _find_page_by_node_id(context, node_id)
    if page:
        page_id = _page_node_id(page)
        if node_id == page_id:
            return {
                key: value
                for key, value in page.items()
                if key not in {"visuals", "groups"}
            }
        if node_id == f"{page_id}/groups":
            return page.get("groups", [])
        if node_type == "group":
            group_id = node_id.rsplit("/", 1)[-1]
            return next(
                (
                    group
                    for group in page.get("groups", [])
                    if _node_segment(group.get("id")) == group_id
                ),
                None,
            )
        if node_type == "visual":
            visual_id = node_id.rsplit("/", 1)[-1]
            return next(
                (
                    visual
                    for visual in page.get("visuals", [])
                    if _node_segment(visual.get("id")) == visual_id
                ),
                None,
            )
    return None


def _find_table_by_node_id(
    context: dict[str, Any], node_id: str
) -> dict[str, Any] | None:
    for table in context["semantic_model"].get("tables", []):
        table_id = _table_node_id(table)
        if node_id == table_id or node_id.startswith(f"{table_id}/"):
            return table
    return None


def _find_page_by_node_id(
    context: dict[str, Any], node_id: str
) -> dict[str, Any] | None:
    for page in context.get("pages", []):
        page_id = _page_node_id(page)
        if node_id == page_id or node_id.startswith(f"{page_id}/"):
            return page
    return None


def _fallback_yaml(data: Any, indent: int = 0) -> str:
    spaces = " " * indent
    if data is None:
        return "null"
    if isinstance(data, bool):
        return "true" if data else "false"
    if isinstance(data, (int, float)):
        return str(data)
    if isinstance(data, str):
        return json.dumps(data, ensure_ascii=False)
    if isinstance(data, list):
        if not data:
            return "[]"
        lines = []
        for item in data:
            rendered = _fallback_yaml(item, indent + 2)
            if "\n" in rendered:
                lines.append(f"{spaces}- {rendered.lstrip()}")
            else:
                lines.append(f"{spaces}- {rendered}")
        return "\n".join(lines)
    if isinstance(data, dict):
        if not data:
            return "{}"
        lines = []
        for key, value in data.items():
            rendered = _fallback_yaml(value, indent + 2)
            if "\n" in rendered:
                lines.append(f"{spaces}{key}:")
                lines.append(rendered)
            else:
                lines.append(f"{spaces}{key}: {rendered}")
        return "\n".join(lines)
    return json.dumps(str(data), ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate navigable YAML context for a Power BI PBIP dashboard."
    )
    parser.add_argument("project", help="Path to a .pbip file or its containing project folder.")
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--map",
        action="store_true",
        help="Print only the navigable tree map with node ids.",
    )
    output_group.add_argument(
        "--node",
        help="Print one detailed node by id, for example semantic_model/tables/Sales/measures.",
    )
    output_group.add_argument(
        "--full",
        action="store_true",
        help="Print the full dashboard context. This is the default for compatibility.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root used to make source references relative. Defaults to current directory.",
    )
    parser.add_argument(
        "--include-lineage",
        action="store_true",
        help="Include full reverse lineage maps. Default output keeps lineage summarized.",
    )
    args = parser.parse_args(argv)

    context = build_dashboard_context(
        args.project,
        root=args.root,
        include_lineage=args.include_lineage,
    )
    if args.map:
        output = build_dashboard_tree_map(context)
    elif args.node:
        output = build_dashboard_node(context, args.node)
    else:
        output = context
    write_stdout(dump_yaml(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
