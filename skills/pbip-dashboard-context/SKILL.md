---
name: pbip-dashboard-context
description: Use when exploring, explaining, reviewing, or answering questions about Power BI PBIP/PBIR/TMDL dashboards, especially when dashboards have many pages, visuals, JSON files, measures, SQL queries, or semantic-model objects.
---

# PBIP Dashboard Context

Use this skill to build LLM-sized context for Power BI dashboards saved as PBIP projects. The goal is navigation, not dumping every file: generate a tree map first, then inspect only the nodes needed for the user's question.

## Workflow

1. Identify the dashboard `.pbip` file or its project folder.
2. Prefer the repo-local generator when it exists:
   - `tools/powerbi_dashboard_context.py`
3. Otherwise use this bundled script:
   - `scripts/powerbi_dashboard_context.py`
4. Generate the map before reading detailed nodes.
5. Pick node IDs from the map and inspect focused nodes.
6. Use `--full` only for debugging small dashboards or validating extraction behavior.

## Commands

Map the dashboard tree:

```powershell
python tools\powerbi_dashboard_context.py "<dashboard.pbip>" --root . --map
```

Inspect one node:

```powershell
python tools\powerbi_dashboard_context.py "<dashboard.pbip>" --root . --node "semantic_model/tables/_Measures/measures"
python tools\powerbi_dashboard_context.py "<dashboard.pbip>" --root . --node "pages/<page_id>/visuals/<visual_id>"
```

Use the bundled script if the repo does not contain `tools\powerbi_dashboard_context.py`:

```powershell
python "<skill_dir>\scripts\powerbi_dashboard_context.py" "<dashboard.pbip>" --root . --map
```

## Node Types

Common node IDs:

- `dashboard`: dashboard summary and source references.
- `report`: report-level settings, assets, bookmarks, and counts.
- `report/assets`: registered resources and shared theme assets.
- `report/bookmarks`: bookmark list and source files.
- `semantic_model`: model metadata, sources, relationships summary.
- `semantic_model/tables`: compact table directory.
- `semantic_model/tables/<table>`: one table summary.
- `semantic_model/tables/<table>/columns`: table columns.
- `semantic_model/tables/<table>/measures`: table measures with dependencies and TMDL `source_ref`.
- `semantic_model/tables/<table>/partitions`: Power Query/native query sources and SQL table references.
- `semantic_model/relationships`: relationship definitions when present.
- `pages`: page directory.
- `pages/<page_id>`: one page summary, filters, layout, child nodes.
- `pages/<page_id>/visuals/<visual_id>`: one visual's type, position, query refs, semantic dependencies, and JSON `source_ref`.
- `lineage`: summary of visual usage and model usage.
- `quality`: extraction warnings, unresolved references, and confidence flags.

## Reading Strategy

- Start with `--map` and summarize counts, major pages, major tables, and suspicious quality flags.
- For measure questions, inspect `semantic_model/tables/<table>/measures`; do not paste full DAX unless the user asks. The `source_ref` points to the TMDL file.
- For SQL/source questions, inspect `semantic_model/tables/<table>/partitions`; the SQL/M lives in the TMDL `source_ref`.
- For visual questions, inspect the specific `pages/<page_id>/visuals/<visual_id>` node, then inspect referenced measures/tables as needed.
- If the map is still too large, use shell filtering over the YAML output or run a small Python snippet that calls `build_dashboard_tree_map()` and prints only node IDs matching a type or label.

## Output Contract

Paths in YAML are relative to the dashboard project root, with `dashboard.path_root` preserving where that project lives inside the repo. Example:

```yaml
dashboard:
  path_root: Compras y Ventas/Ventas/Análisis de desplazamientos
  pbip_path: Análisis de desplazamientos.pbip
  report_path: Análisis de desplazamientos.Report
  semantic_model_path: Análisis de desplazamientos.SemanticModel
```

The output is a directory and usability summary. It should reference DAX, M, SQL, and visual JSON files with `source_ref` instead of embedding large source bodies.

## Common Mistakes

- Do not load every `visual.json` manually before generating the map.
- Do not start with `--full` on large dashboards.
- Do not treat unresolved references as bugs automatically; Power BI field parameters, hidden helper measures, or unsupported/custom visuals may require follow-up inspection.
- On Windows, prefer `$env:PYTHONDONTWRITEBYTECODE='1'` before test runs to avoid creating `__pycache__` in repos.
