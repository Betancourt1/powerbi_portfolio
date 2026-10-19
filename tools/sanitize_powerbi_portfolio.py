#!/usr/bin/env python3
"""Create a safe-to-share copy of PBIP dashboards.

The script copies tracked dashboard files, removes obvious data payloads, and
replaces Power Query sources in TMDL files with deterministic synthetic rows.
It writes to a destination folder so the working PBIP projects stay untouched.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DATA_EXTENSIONS = {
    ".abf",
    ".csv",
    ".feather",
    ".jsonl",
    ".parquet",
    ".pbix",
    ".xls",
    ".xlsb",
    ".xlsm",
    ".xlsx",
}

TEXT_EXTENSIONS = {
    ".gitignore",
    ".json",
    ".md",
    ".pbip",
    ".pbir",
    ".platform",
    ".tmdl",
    ".txt",
    ".yaml",
    ".yml",
}

ARTICLE_COUNT = 200
WAREHOUSE_COUNT = 10
WAREHOUSE_KEY_WIDTH = 4
INVENTORY_TASK_COUNT = 80
INVENTORY_TASK_LINES = 10
INVENTORY_TASK_ROWS = INVENTORY_TASK_COUNT * INVENTORY_TASK_LINES
DISPLACEMENT_START_YEAR = 2023
DISPLACEMENT_MONTHS = 44
DISPLACEMENT_ROWS = ARTICLE_COUNT * DISPLACEMENT_MONTHS
DISPLACEMENT_CLIENT_COUNT = 60
DISPLACEMENT_SUPPLIER_COUNT = 12
DISPLACEMENT_VENDOR_COUNT = 12
DISPLACEMENT_NESPRESSO_VENDOR_COUNT = 8
DISPLACEMENT_CATEGORY_COUNT = 8
DISPLACEMENT_SERIES_COUNT = 6
HISTORY_YEARS = 3
HISTORY_START_YEAR = 2024
HISTORY_MONTHS = HISTORY_YEARS * 12
PROJECTION_HISTORY_START_YEAR = 2012
PROJECTION_HISTORY_START_MONTH = 1
PROJECTION_HISTORY_MONTHS = (2026 - PROJECTION_HISTORY_START_YEAR) * 12 + 6
PROJECTION_FORECAST_START_YEAR = 2026
PROJECTION_FORECAST_START_MONTH = 7
PROJECTION_FORECAST_MONTHS = 9
PROJECTION_GENERATED_YEAR = 2026
PROJECTION_GENERATED_MONTH = 6

DEFAULT_REDACT_TERMS = [
    "hana.vam.gdl",
    "VINOSA_PROD",
    "VINOSA",
    "VAMSA",
    "SBO_",
    "Vinos America",
    "aws-0-us-west-1.pooler.supabase.com",
    "supabase.com",
]

FINDING_PATTERNS = {
    "ip_address": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"),
    "sap_hana_connector": re.compile(r"\bSapHana\.Database\b", re.IGNORECASE),
    "sql_connector": re.compile(r"\b(?:Sql|PostgreSQL|MySQL|Oracle)\.Database\b", re.IGNORECASE),
    "native_query": re.compile(r"\bValue\.NativeQuery\b", re.IGNORECASE),
    "file_or_web_source": re.compile(
        r"\b(?:File\.Contents|Excel\.Workbook|Web\.Contents|OData\.Feed)\b",
        re.IGNORECASE,
    ),
    "powerbi_service_connection": re.compile(
        r"powerbi://|api\.powerbi\.com|semanticmodelid|ClaimsToken|myorg",
        re.IGNORECASE,
    ),
    "power_platform_dataflow": re.compile(
        r"PowerPlatform\.Dataflows|workspaceId|dataflowId",
        re.IGNORECASE,
    ),
    "company_term": re.compile(r"\b(?:VINOSA|VAMSA|SBO_)\b", re.IGNORECASE),
}

PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)
SYNTHETIC_LOGO_PATH = Path("assets/portfolio_fictitious_logo.png")


@dataclass
class Column:
    name: str
    data_type: str
    calculated: bool
    source_column: str | None = None


@dataclass
class Report:
    copied_files: int = 0
    skipped_files: int = 0
    sanitized_partitions: int = 0
    sanitized_expressions: int = 0
    sanitized_connections: int = 0
    normalized_model_metadata: int = 0
    replaced_images: int = 0
    redacted_files: int = 0
    findings: list[dict[str, str]] | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "copied_files": self.copied_files,
            "skipped_files": self.skipped_files,
            "sanitized_partitions": self.sanitized_partitions,
            "sanitized_expressions": self.sanitized_expressions,
            "sanitized_connections": self.sanitized_connections,
            "normalized_model_metadata": self.normalized_model_metadata,
            "replaced_images": self.replaced_images,
            "redacted_files": self.redacted_files,
            "findings": self.findings or [],
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a sanitized PBIP portfolio copy with synthetic query data."
    )
    parser.add_argument(
        "--source",
        default=".",
        help="Source repo root. Defaults to the current directory.",
    )
    parser.add_argument(
        "--dest",
        default="dist/portfolio_sanitized",
        help="Destination folder for the sanitized copy.",
    )
    parser.add_argument(
        "--rows",
        type=int,
        default=ARTICLE_COUNT,
        help=(
            "Minimum synthetic rows for generic imported tables. "
            "Portfolio article, warehouse, and date history counts stay fixed."
        ),
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Delete the destination before regenerating it.",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Sanitize the PBIP projects in the source folder instead of creating a copy.",
    )
    parser.add_argument(
        "--redact-term",
        action="append",
        default=[],
        help="Extra literal term to redact in copied text files. Repeat as needed.",
    )
    parser.add_argument(
        "--report",
        default=None,
        help="Optional JSON report path. Defaults to <dest>/_sanitize_report.json.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if the sanitized copy still contains risky source patterns.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source = Path(args.source).resolve()
    dest = Path(args.dest).resolve()

    if not source.exists():
        print(f"Source does not exist: {source}", file=sys.stderr)
        return 2
    if not args.in_place and (
        source == dest or source in dest.parents and dest.name in {"", ".", ".."}
    ):
        print("Destination must be a concrete folder outside the source root itself.", file=sys.stderr)
        return 2
    if args.rows < 1:
        print("--rows must be at least 1.", file=sys.stderr)
        return 2

    report = Report()
    if args.in_place:
        target = source
    else:
        copy_tracked_files(source, dest, clean=args.clean, report=report)
        target = dest
        report.replaced_images += replace_logo_images(target, source / SYNTHETIC_LOGO_PATH)
        report.redacted_files += redact_text_files(target, DEFAULT_REDACT_TERMS + args.redact_term)

    report.sanitized_connections += sanitize_pbir_connections(target)
    report.normalized_model_metadata += normalize_model_metadata(target)
    report.sanitized_partitions += sanitize_table_tmdl_files(target, args.rows)
    report.sanitized_expressions += sanitize_expression_tmdl_files(target)
    report.sanitized_expressions += sanitize_tmdl_scripts(target)
    report.findings = scan_findings(target, portfolio_only=args.in_place)

    report_path = Path(args.report).resolve() if args.report else target / "_sanitize_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report.as_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Sanitized {'projects' if args.in_place else 'copy'}: {target}")
    print(f"Report: {report_path}")
    print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))

    if args.check and report.findings:
        return 1
    return 0


def copy_tracked_files(source: Path, dest: Path, clean: bool, report: Report) -> None:
    if dest.exists() and clean:
        if len(dest.parts) <= 3:
            raise RuntimeError(f"Refusing to clean suspiciously broad destination: {dest}")
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    for rel in git_ls_files(source):
        rel_path = Path(rel)
        if should_skip(rel):
            report.skipped_files += 1
            continue
        src = source / rel_path
        dst = dest / rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        report.copied_files += 1


def git_ls_files(source: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=source,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    raw_paths = result.stdout.split(b"\0")
    paths = []
    for raw_path in raw_paths:
        if raw_path:
            paths.append(raw_path.decode("utf-8", errors="surrogateescape"))
    return paths


def should_skip(rel: str) -> bool:
    normalized = rel.replace("\\", "/")
    lower = normalized.lower()
    parts = lower.split("/")

    if lower.endswith("/.pbi/localsettings.json") or lower.endswith("/.pbi/cache.abf"):
        return True
    if "tmdlscripts" in parts:
        return True
    if parts[0] in {"tools", "docs", "skills"}:
        return True
    if Path(lower).suffix in DATA_EXTENSIONS:
        return True
    return False


def sanitize_pbir_connections(dest: Path) -> int:
    count = 0
    placeholder = {
        "connectionString": (
            'Data Source="synthetic-portfolio";'
            'initial catalog="Synthetic Portfolio Model";'
            "access mode=readonly"
        )
    }
    for path in dest.rglob("*.pbir"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        dataset_reference = data.get("datasetReference")
        if not isinstance(dataset_reference, dict):
            continue
        by_connection = dataset_reference.get("byConnection")
        if not isinstance(by_connection, dict) or "connectionString" not in by_connection:
            continue
        dataset_reference["byConnection"] = placeholder
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        count += 1
    return count


def normalize_model_metadata(dest: Path) -> int:
    count = 0
    for path in dest.rglob("*.SemanticModel/definition/database.tmdl"):
        text = path.read_text(encoding="utf-8")
        new_text = re.sub(
            r"(?m)^(\s*compatibilityLevel:\s*)\d+\s*$",
            r"\g<1>1606",
            text,
        )
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            count += 1

    for path in dest.rglob("*.SemanticModel/definition/cultures/*.tmdl"):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"(?m)^cultureInfo\s+.+$", text)
        if match is None:
            continue
        new_text = match.group(0).rstrip() + "\n"
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            count += 1
    return count


def sanitize_table_tmdl_files(dest: Path, rows: int) -> int:
    count = 0
    for path in dest.rglob("*.SemanticModel/definition/tables/*.tmdl"):
        text = path.read_text(encoding="utf-8")
        columns = parse_columns(text)
        context_name = normalize_name(str(path.relative_to(dest)))
        new_text, file_count = replace_m_partition_sources(text, columns, rows, path.stem, context_name)
        if file_count:
            path.write_text(new_text, encoding="utf-8")
            count += file_count
    return count


def sanitize_expression_tmdl_files(dest: Path) -> int:
    count = 0
    for path in dest.rglob("*.SemanticModel/definition/expressions.tmdl"):
        text = path.read_text(encoding="utf-8")
        new_text, file_count = replace_expression_bodies(text)
        if file_count:
            path.write_text(new_text, encoding="utf-8")
            count += file_count
    return count


def sanitize_tmdl_scripts(dest: Path) -> int:
    count = 0
    for path in dest.rglob("*.SemanticModel/TMDLScripts/*.tmdl"):
        text = path.read_text(encoding="utf-8")
        if any(regex.search(text) for regex in FINDING_PATTERNS.values()):
            path.write_text(
                "// Original query script removed from the public portfolio.\n",
                encoding="utf-8",
            )
            count += 1
    return count


def parse_columns(text: str) -> list[Column]:
    columns: list[Column] = []
    current: Column | None = None

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("column "):
            if current:
                columns.append(current)
            name, calculated = parse_column_name(stripped[len("column ") :])
            current = Column(name=name, data_type="string", calculated=calculated)
            continue
        if current is None:
            continue
        if stripped.startswith("dataType:"):
            current.data_type = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("sourceColumn:"):
            current.source_column = unquote_name(stripped.split(":", 1)[1].strip())
    if current:
        columns.append(current)

    return columns


def parse_column_name(raw: str) -> tuple[str, bool]:
    raw = raw.rstrip()
    if raw.startswith("'"):
        end = raw.find("'", 1)
        while end != -1 and end + 1 < len(raw) and raw[end + 1] == "'":
            end = raw.find("'", end + 2)
        if end != -1:
            name = raw[1:end].replace("''", "'")
            return name, raw[end + 1 :].lstrip().startswith("=")
    if " = " in raw:
        return raw.split(" = ", 1)[0].strip(), True
    if raw.endswith(" ="):
        return raw[:-2].strip(), True
    return raw.strip(), False


def unquote_name(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
        return raw[1:-1]
    return raw


def replace_m_partition_sources(
    text: str,
    columns: list[Column],
    rows: int,
    table_name: str,
    context_name: str,
) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    in_m_partition = False
    skip_source = False
    source_indent = 0
    count = 0

    for line in lines:
        if skip_source:
            if line.strip() and indentation(line) <= source_indent:
                skip_source = False
            else:
                continue

        stripped = line.strip()
        if stripped.startswith("partition "):
            in_m_partition = re.search(r"\s=\s*m\s*$", stripped) is not None
        elif starts_table_child(stripped) and not stripped.startswith("source"):
            in_m_partition = False

        if in_m_partition and stripped.startswith("source"):
            indent = line[: len(line) - len(line.lstrip())]
            out.extend(generate_m_source(indent, columns, rows, table_name, context_name))
            source_indent = indentation(line)
            skip_source = True
            count += 1
            continue

        out.append(line)

    return "".join(out), count


def starts_table_child(stripped: str) -> bool:
    return stripped.startswith(
        (
            "column ",
            "measure ",
            "partition ",
            "hierarchy ",
            "annotation ",
            "variation ",
        )
    )


def indentation(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def generate_m_source(
    indent: str,
    columns: list[Column],
    rows: int,
    table_name: str,
    context_name: str,
) -> list[str]:
    source_columns = [col for col in columns if not col.calculated]
    if not source_columns:
        source_columns = [Column(name="SyntheticRow", source_column="SyntheticRow", data_type="int64", calculated=False)]
    if normalize_name(table_name) == "condiciones":
        return generate_conditions_source(indent, source_columns)
    row_count = synthetic_row_count(table_name, source_columns, rows, context_name)

    field_lines = []
    for index, col in enumerate(source_columns):
        field_name = col.source_column or col.name
        comma = "," if index < len(source_columns) - 1 else ""
        field_lines.append(
            f"{indent}\t\t\t\t\t{m_field(field_name)} = "
            f"{m_value_expression(field_name, col.data_type, row_count, table_name, context_name)}{comma}\n"
        )

    type_pairs = [
        f"{{{m_string(col.source_column or col.name)}, {power_query_type(col.data_type)}}}"
        for col in source_columns
    ]

    return [
        f"{indent}source =\n",
        f"{indent}\t\tlet\n",
        f"{indent}\t\t\tRows = {{1..{row_count}}},\n",
        f"{indent}\t\t\tRaw = Table.FromRecords(List.Transform(Rows, each [\n",
        *field_lines,
        f"{indent}\t\t\t])),\n",
        f"{indent}\t\t\tTyped = Table.TransformColumnTypes(Raw, {{{', '.join(type_pairs)}}})\n",
        f"{indent}\t\tin\n",
        f"{indent}\t\t\tTyped\n",
    ]


def generate_conditions_source(indent: str, columns: list[Column]) -> list[str]:
    field_name = columns[0].source_column or columns[0].name
    values = ["Ninguno", "Incluir comprometido", "Incluir pendiente por recibir"]
    rows = ", ".join(f"{{{m_string(value)}}}" for value in values)
    return [
        f"{indent}source =\n",
        f"{indent}\t\tlet\n",
        f"{indent}\t\t\tTyped = #table({{{m_string(field_name)}}}, {{{rows}}})\n",
        f"{indent}\t\tin\n",
        f"{indent}\t\t\tTyped\n",
    ]


def synthetic_row_count(
    table_name: str,
    columns: list[Column],
    requested_rows: int,
    context_name: str,
) -> int:
    names = [normalize_name(col.source_column or col.name) for col in columns]
    table_key = normalize_name(table_name)
    if is_projection_context(context_name):
        if any(token in table_key for token in ["forecast", "proyeccion", "pronostico"]):
            return ARTICLE_COUNT * PROJECTION_FORECAST_MONTHS
        if "desplazamiento" in table_key:
            return ARTICLE_COUNT * PROJECTION_HISTORY_MONTHS

    if is_inventory_tasks_context(context_name):
        if table_key == "tareas":
            return INVENTORY_TASK_ROWS
        if table_key == "ajustes":
            return INVENTORY_TASK_COUNT

    if is_displacement_analysis_context(context_name):
        displacement_rows = {
            "desplazamientos": DISPLACEMENT_ROWS,
            "articulos": ARTICLE_COUNT,
            "clientes": DISPLACEMENT_CLIENT_COUNT,
            "proveedor": DISPLACEMENT_SUPPLIER_COUNT,
            "vendedor": DISPLACEMENT_VENDOR_COUNT,
            "vendedor_nespresso": DISPLACEMENT_NESPRESSO_VENDOR_COUNT,
            "almacenes": WAREHOUSE_COUNT,
            "categoria": DISPLACEMENT_CATEGORY_COUNT,
            "series": DISPLACEMENT_SERIES_COUNT,
            "existencias": ARTICLE_COUNT * WAREHOUSE_COUNT,
            "z_itemspe": 60,
            "z_productos_prioridad": 50,
            "z_lista": ARTICLE_COUNT,
        }
        if table_key in displacement_rows:
            return displacement_rows[table_key]

    has_article = any(is_article_field(name) for name in names)
    has_warehouse = any(is_warehouse_field(name, table_key) for name in names)
    has_date = any(is_date_field(name, col.data_type) for name, col in zip(names, columns))

    if is_rotation_context(context_name):
        compact_table = table_key.replace("_", "")
        if compact_table in {"articulos", "articles", "existenciashoy", "existenciastoday"}:
            return max(requested_rows, ARTICLE_COUNT)
        if has_article and has_date:
            return ARTICLE_COUNT * HISTORY_MONTHS

    if has_warehouse and not has_article and not has_date:
        return WAREHOUSE_COUNT
    if has_date and not has_article and not has_warehouse:
        return HISTORY_MONTHS
    return max(requested_rows, ARTICLE_COUNT)


def replace_expression_bodies(text: str) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    skipping = False
    count = 0

    for line in lines:
        stripped = line.strip()
        if skipping:
            if stripped and indentation(line) <= 1:
                skipping = False
            else:
                continue

        expression_match = re.match(r"^(\s*expression .+?)\s*=\s*(.*)$", line.rstrip("\r\n"))
        if expression_match:
            out.append(f"{expression_match.group(1)} =\n")
            indent = line[: len(line) - len(line.lstrip())] + "\t\t"
            out.append(f'{indent}#table({{"synthetic_note"}}, {{{{ "Synthetic source removed" }}}})\n')
            skipping = True
            count += 1
            continue

        out.append(line)

    return "".join(out), count


def m_value_expression(
    name: str,
    data_type: str,
    row_count: int,
    table_name: str,
    context_name: str,
) -> str:
    normalized = normalize_name(name)
    normalized_table = normalize_name(table_name)
    dtype = data_type.lower()

    inventory_value = m_inventory_task_value_expression(normalized, normalized_table)
    if is_inventory_tasks_context(context_name) and inventory_value is not None:
        return inventory_value

    displacement_value = m_displacement_analysis_value_expression(normalized, normalized_table)
    if is_displacement_analysis_context(context_name) and displacement_value is not None:
        return displacement_value

    if dtype in {"int64", "int32", "integer"}:
        return m_int_expression(normalized, row_count, normalized_table, context_name)
    if dtype in {"double", "decimal", "currency", "single"}:
        return m_decimal_expression(normalized, row_count, normalized_table, context_name)
    if dtype in {"date", "datetime", "datetimezone"}:
        date_expr = m_base_date_expression(normalized, row_count, normalized_table, context_name)
        if dtype == "date":
            return date_expr
        if dtype == "datetimezone":
            return f"DateTimeZone.From(DateTime.From({date_expr}))"
        return f"DateTime.From({date_expr})"
    if dtype in {"boolean", "bool"}:
        return "Number.Mod(_, 2) = 1"
    return m_text_expression(normalized, name, table_name)


def m_int_expression(
    normalized_name: str,
    row_count: int,
    normalized_table: str,
    context_name: str,
) -> str:
    date_expr = m_base_date_expression(normalized_name, row_count, normalized_table, context_name)
    projection_context = is_projection_context(context_name)
    if any(token in normalized_name for token in ["year", "ano"]):
        return f"Date.Year({date_expr})"
    if any(token in normalized_name for token in ["month", "mes"]):
        return f"Date.Month({date_expr})"
    if any(token in normalized_name for token in ["day", "dia"]):
        return "1"
    if any(token in normalized_name for token in ["purpackun", "pack", "empaque"]):
        return m_pack_units_expression()
    if projection_context and "pendiente" in normalized_name:
        return f"Number.Round({m_item_base_expression()} * (0.08 + Number.Mod({m_item_index_expression()} * 5, 18) / 100), 0)"
    if projection_context and "cantidad" in normalized_name and "desplazamiento" in normalized_table:
        return f"Number.Round({m_projection_demand_expression(row_count, normalized_table, context_name)}, 0)"
    if normalized_name == "itmsgrpcod":
        return f"100 + Number.Mod({m_item_index_expression()}, 4)"
    if any(token in normalized_name for token in ["cantidad", "qty", "existencia", "stock", "pendiente"]):
        return "10 + Number.Mod(_ * 3, 250)"
    return "_"


def m_decimal_expression(
    normalized_name: str,
    row_count: int,
    normalized_table: str,
    context_name: str,
) -> str:
    compact_name = normalized_name.replace("_", "")
    if compact_name in {
        "0lcedis",
        "listatiendas",
        "listatiendas2",
        "etiquetastiendas",
        "etiquetastiendas2",
    }:
        multipliers = {
            "0lcedis": "1.00",
            "listatiendas": "1.08",
            "listatiendas2": "1.12",
            "etiquetastiendas": "1.04",
            "etiquetastiendas2": "1.06",
        }
        return f"Number.Round({m_tier_price_expression()} * {multipliers[compact_name]}, 2)"

    if (
        is_rotation_context(context_name)
        and normalized_table.replace("_", "") == "historialexistencias"
        and any(token in compact_name for token in ["existencia", "stock"])
    ):
        return f"Number.Round({m_rotation_inventory_expression(row_count)}, 2)"

    if (
        is_rotation_context(context_name)
        and normalized_table.replace("_", "") == "desplazamientos"
        and compact_name == "recolecciones"
    ):
        return f"Number.From({m_rotation_collection_count_expression(row_count)})"

    projection_context = is_projection_context(context_name)
    forecast_table = is_forecast_table(normalized_table)
    demand_expr = m_projection_demand_expression(row_count, normalized_table, context_name)

    if projection_context and forecast_table:
        if normalized_name == "y_hat":
            return f"Number.Round({demand_expr}, 2)"
        if "lower_bound" in normalized_name:
            return f"Number.Round({demand_expr} * 0.84, 2)"
        if "upper_bound" in normalized_name:
            return f"Number.Round({demand_expr} * 1.18, 2)"
        if "zeros_ratio" in normalized_name:
            return (
                f"Number.Round(if {m_item_index_expression()} <= 40 then 0.03 "
                f"else if {m_item_index_expression()} <= 80 then 0.12 else 0.28, 2)"
            )
        if "cv_interarrival" in normalized_name:
            return (
                f"Number.Round(if {m_item_index_expression()} <= 40 then 0.35 "
                f"else if {m_item_index_expression()} <= 80 then 0.65 else 1.1, 2)"
            )
        if "cv_demand" in normalized_name:
            return (
                f"Number.Round(if {m_item_index_expression()} <= 40 then 0.22 "
                f"else if {m_item_index_expression()} <= 80 then 0.42 else 0.78, 2)"
            )

    if projection_context and "desplazamiento" in normalized_table:
        if "valor_unitario" in normalized_name or "precio" in normalized_name:
            return m_unit_price_expression()
        if any(token in normalized_name for token in ["importe", "subtotal", "total", "venta", "valor"]):
            return f"Number.Round({demand_expr} * {m_unit_price_expression()}, 2)"
        if "descuento" in normalized_name:
            return f"Number.Round({demand_expr} * {m_unit_price_expression()} * 0.04, 2)"

    if projection_context and any(token in normalized_name for token in ["existencia", "stock"]):
        return (
            f"Number.Round({m_item_base_expression()} * "
            f"(0.85 + Number.Mod({m_item_index_expression()} * 7, 90) / 100), 0)"
        )
    if projection_context and "comprometido" in normalized_name:
        return f"Number.Round({m_item_base_expression()} * (0.04 + Number.Mod({m_item_index_expression()} * 3, 14) / 100), 0)"

    if any(token in normalized_name for token in ["porcentaje", "percent", "ratio", "tasa"]):
        return "List.Min({0.95, Number.Round(Number.Mod(_, 30) / 100, 2)})"
    if any(token in normalized_name for token in ["total", "importe", "subtotal", "venta", "costo", "precio", "valor"]):
        return "Number.Round(1000 + Number.Mod(_ * 137.5, 50000), 2)"
    if any(token in normalized_name for token in ["cantidad", "qty", "existencia", "stock"]):
        return "Number.Round(5 + Number.Mod(_ * 2.5, 500), 2)"
    return "Number.From(_)"


def m_text_expression(normalized_name: str, original_name: str, table_name: str) -> str:
    table_key = normalize_name(table_name)
    if normalized_name == "itmsgrpnam":
        item = m_item_index_expression()
        return (
            f"if Number.Mod({item}, 4) = 1 then {m_string('Artículos')} "
            f"else if Number.Mod({item}, 4) = 2 then {m_string('Maquinas')} "
            f"else if Number.Mod({item}, 4) = 3 then {m_string('Promocionales')} "
            f"else {m_string('Valor Agregado')}"
        )
    if normalized_name == "prioritario":
        return f"if {m_item_index_expression()} <= 25 then {m_string('Y')} else {m_string('N')}"
    if normalized_name == "best_model":
        return (
            f"if {m_item_index_expression()} <= 35 then {m_string('holtwinters')} "
            f"else if {m_item_index_expression()} <= 80 then {m_string('auto_arima')} "
            f"else {m_string('croston')}"
        )
    if (
        "itemcode" in normalized_name
        or "articulo" in normalized_name
        or normalized_name.replace("_", "") == "codsap"
    ):
        return m_article_key_expression()
    if normalized_name in {"tipo", "type"} and "desplazamiento" in table_key:
        return (
            f"if Number.Mod({m_item_index_expression()}, 5) = 0 "
            f"then {m_string('Transferencia')} else {m_string('Venta')}"
        )
    if is_warehouse_field(normalized_name, table_key):
        return m_warehouse_key_expression(table_key)
    if "serie_id" in normalized_name or "combinacion" in normalized_name:
        return (
            f"{m_article_key_expression()} & {m_string('-')} & "
            f"{m_warehouse_key_expression(table_key)}"
        )
    if "cardcode" in normalized_name or "cliente" in normalized_name:
        return f"{m_string('CLI-')} & Text.PadStart(Text.From(_), 3, {m_string('0')})"
    if "slpcode" in normalized_name or "vendedor" in normalized_name:
        return f"{m_string('VEN-')} & Text.PadStart(Text.From(_), 3, {m_string('0')})"
    if "proveedor" in normalized_name:
        return m_supplier_expression()
    if "categoria" in normalized_name or "grupo" in normalized_name:
        return f"{m_string('Categoria ')} & Text.PadStart(Text.From(_), 3, {m_string('0')})"
    if "documento" in normalized_name or "doc" in normalized_name:
        return f"{m_string('DOC-')} & Text.PadStart(Text.From(_), 5, {m_string('0')})"
    if "uuid" in normalized_name:
        return f"{m_string('SYNTH-')} & Text.PadStart(Text.From(_), 8, {m_string('0')})"
    label = clean_label(original_name)
    return f"{m_string(label + ' ')} & Text.PadStart(Text.From(_), 3, {m_string('0')})"


def m_article_key_expression() -> str:
    return (
        f"{m_string('ART-')} & "
        f"Text.PadStart(Text.From(Number.Mod(_ - 1, {ARTICLE_COUNT}) + 1), 3, {m_string('0')})"
    )


def m_item_index_expression() -> str:
    return f"(Number.Mod(_ - 1, {ARTICLE_COUNT}) + 1)"


def m_warehouse_key_expression(normalized_table: str) -> str:
    if any(token in normalized_table for token in ["almacen", "warehouse", "bodega"]):
        warehouse_index = f"Number.Mod(_ - 1, {WAREHOUSE_COUNT}) + 1"
    else:
        warehouse_index = (
            f"Number.Mod(Number.IntegerDivide({m_item_index_expression()} - 1, 2), "
            f"{WAREHOUSE_COUNT}) + 1"
        )
    return (
        f"{m_string('ALM-')} & "
        f"Text.PadStart(Text.From({warehouse_index}), "
        f"{WAREHOUSE_KEY_WIDTH}, {m_string('0')})"
    )


def m_pack_units_expression() -> str:
    item = m_item_index_expression()
    return f"if Number.Mod({item}, 4) = 0 then 24 else if Number.Mod({item}, 3) = 0 then 12 else 6"


def m_item_base_expression() -> str:
    item = m_item_index_expression()
    return (
        f"(if {item} <= 12 then 240 + {item} * 9 "
        f"else if {item} <= 40 then 95 + Number.Mod({item} * 11, 70) "
        f"else if {item} <= 80 then 35 + Number.Mod({item} * 7, 45) "
        f"else 8 + Number.Mod({item} * 5, 20))"
    )


def m_supplier_expression() -> str:
    item = m_item_index_expression()
    return (
        f"if {item} <= 35 then {m_string('Proveedor Sintético 01')} "
        f"else if {item} <= 65 then {m_string('Proveedor Sintético 02')} "
        f"else if {item} <= 90 then {m_string('Proveedor Sintético 03')} "
        f"else if {item} <= 112 then {m_string('Proveedor Sintético 04')} "
        f"else if {item} <= 132 then {m_string('Proveedor Sintético 05')} "
        f"else if {item} <= 150 then {m_string('Proveedor Sintético 06')} "
        f"else if {item} <= 165 then {m_string('Proveedor Sintético 07')} "
        f"else if {item} <= 177 then {m_string('Proveedor Sintético 08')} "
        f"else if {item} <= 186 then {m_string('Proveedor Sintético 09')} "
        f"else if {item} <= 193 then {m_string('Proveedor Sintético 10')} "
        f"else if {item} <= 198 then {m_string('Proveedor Sintético 11')} "
        f"else {m_string('Proveedor Sintético 12')}"
    )


def m_tier_price_expression() -> str:
    item = m_item_index_expression()
    return (
        f"(if {item} <= 50 then 60 + {item} * 2 "
        f"else if {item} <= 110 then 220 + ({item} - 51) * 6 "
        f"else if {item} <= 155 then 650 + ({item} - 111) * 18 "
        f"else if {item} <= 185 then 1650 + ({item} - 156) * 70 "
        f"else 4300 + ({item} - 186) * 120)"
    )


def m_rotation_inventory_expression(row_count: int) -> str:
    item = m_item_index_expression()
    month = m_month_index_expression(row_count, HISTORY_MONTHS)
    return (
        f"(let item = {item}, month = {month}, "
        f"base = 75 + Number.Mod(item * 17, 380), "
        f"season = 1 + 0.16 * Number.Sin((Number.Mod(month, 12) + 1) * 0.523599) "
        f"+ (if Number.Mod(month, 12) >= 9 then 0.08 else 0), "
        f"trend = 1 + month * 0.002, "
        f"noise = 1 + (Number.Mod(item * 7 + month * 11, 19) - 9) / 100, "
        f"value = base * season * trend * noise "
        f"in List.Max({{1, value}}))"
    )


def m_rotation_collection_count_expression(row_count: int) -> str:
    item = m_item_index_expression()
    month = m_month_index_expression(row_count, HISTORY_MONTHS)
    return (
        f"(let item = {item}, month = {month}, "
        f"base = 1 + Number.Mod(item * 7, 6), "
        f"season = if Number.Mod(month, 12) >= 9 then 2 "
        f"else if Number.Mod(month, 12) >= 5 then 1 else 0, "
        f"variation = Number.Mod(item * 11 + month * 5, 3), "
        f"withoutDocument = Number.Mod(item + month * 3, 17) = 0 "
        f"in if withoutDocument then 0 else base + season + variation)"
    )


def m_displacement_analysis_value_expression(
    normalized_name: str,
    normalized_table: str,
) -> str | None:
    item = m_item_index_expression()
    warehouse = f"(Number.Mod(Number.IntegerDivide(_ - 1, {ARTICLE_COUNT}), {WAREHOUSE_COUNT}) + 1)"

    if normalized_table == "desplazamientos":
        month = f"Number.IntegerDivide(_ - 1, {ARTICLE_COUNT})"
        date = (
            f"DateTime.From(Date.AddDays(Date.AddMonths(#date({DISPLACEMENT_START_YEAR}, 1, 1), {month}), "
            f"Number.Mod({item} * 7, 27)))"
        )
        month_date = (
            f"DateTime.From(Date.AddMonths(#date({DISPLACEMENT_START_YEAR}, 1, 1), {month}))"
        )
        client = f"(Number.Mod({item} * 3 + {month} * 7, {DISPLACEMENT_CLIENT_COUNT}) + 1)"
        vendor = f"(Number.Mod({client} - 1, {DISPLACEMENT_VENDOR_COUNT}) + 1)"
        series = f"(Number.Mod({month}, {DISPLACEMENT_SERIES_COUNT}) + 1)"
        quantity = m_displacement_quantity_expression()
        unit_price = m_tier_price_expression()
        discount_rate = f"(Number.Mod({item} + {month}, 4) * 0.05)"
        amount = f"({quantity} * {unit_price})"
        discount = f"({amount} * {discount_rate})"
        subtotal = f"({amount} - {discount})"
        category = f"(Number.Mod({item} - 1, {DISPLACEMENT_CATEGORY_COUNT}) + 1)"
        ieps = f"(if List.Contains({{2, 3}}, {category}) then {subtotal} * 0.08 else 0)"
        iva = f"(({subtotal} + {ieps}) * 0.16)"

        values = {
            "documento": (
                f"if Number.Mod(_, 10) = 0 then {m_string('Nota de crédito')} "
                f"else if Number.Mod(_, 7) = 0 then {m_string('Transferencia')} "
                f"else {m_string('Factura')}"
            ),
            "cardcode": f"{m_string('CLI-')} & Text.PadStart(Text.From({client}), 3, {m_string('0')})",
            "slpcode": f"{m_string('VEN-')} & Text.PadStart(Text.From({vendor}), 3, {m_string('0')})",
            "docnum": f"{m_string('DOC-')} & Text.PadStart(Text.From(_), 6, {m_string('0')})",
            "fechacontable": date,
            "fechadesplazamiento": date,
            "cancelado": f"if Number.Mod(_, 37) = 0 then {m_string('Sí')} else {m_string('No')}",
            "docbase": f"{m_string('BASE-')} & Text.PadStart(Text.From(_), 6, {m_string('0')})",
            "docdestino": f"{m_string('DEST-')} & Text.PadStart(Text.From(_), 6, {m_string('0')})",
            "kit": f"if Number.Mod({item}, 9) = 0 then {m_string('Sí')} else {m_string('No')}",
            "linenum": "Text.From(Number.Mod(_ - 1, 8) + 1)",
            "whscode": f"{m_string('ALM-')} & Text.PadStart(Text.From({warehouse}), 4, {m_string('0')})",
            "itemcode": m_article_key_expression(),
            "cantidad": quantity,
            "valor_unitario": f"Number.Round({unit_price}, 2)",
            "importe": f"Number.Round({amount}, 2)",
            "porcentaje_descto": f"Number.Round({discount_rate} * 100, 0)",
            "descuento": f"Number.Round({discount}, 2)",
            "subtotal": f"Number.Round({subtotal}, 2)",
            "ieps": f"Number.Round({ieps}, 2)",
            "iva": f"Number.Round({iva}, 2)",
            "total": f"Number.Round({subtotal} + {ieps} + {iva}, 2)",
            "comentarios": (
                f"if Number.Mod(_, 37) = 0 then {m_string('Documento cancelado')} "
                f"else if Number.Mod({item}, 11) = 0 then {m_string('Promoción mensual')} "
                f"else {m_string('Venta sintética')}"
            ),
            "series": f"{m_string('SER-')} & Text.PadStart(Text.From({series}), 2, {m_string('0')})",
            "baseref": f"{m_string('REF-')} & Text.PadStart(Text.From(_), 6, {m_string('0')})",
            "uuid": f"{m_string('SYNTH-')} & Text.PadStart(Text.From(_), 8, {m_string('0')})",
            "statusdoc": f"if Number.Mod(_, 37) = 0 then {m_string('Cancelado')} else {m_string('Cerrado')}",
            "transid": f"{m_string('TRX-')} & Text.PadStart(Text.From(_), 7, {m_string('0')})",
            "u_conceptoent": (
                f"if Number.Mod(_, 7) = 0 then {m_string('Transferencia interna')} "
                f"else {m_string('Venta comercial')}"
            ),
            "motivo_de_cierre": (
                f"if Number.Mod(_, 37) = 0 then {m_string('Cancelación administrativa')} "
                f"else {m_string('Operación completada')}"
            ),
            "shiptocode": f"{m_string('DIR-')} & Text.PadStart(Text.From({client}), 3, {m_string('0')})",
            "mesdesplazamiento": month_date,
        }
        return values.get(normalized_name)

    if normalized_table == "articulos":
        category = f"(Number.Mod({item} - 1, {DISPLACEMENT_CATEGORY_COUNT}) + 1)"
        supplier = f"(Number.Mod({item} - 1, {DISPLACEMENT_SUPPLIER_COUNT}) + 1)"
        values = {
            "itemcode": m_article_key_expression(),
            "itemname": m_displacement_article_name_expression(),
            "invntitem": m_string("Y"),
            "cardcode": (
                f"if {category} = 8 then "
                f"(if Number.Mod(Number.IntegerDivide({item}, 8), 2) = 0 then {m_string('PR0095')} else {m_string('PM0381')}) "
                f"else {m_string('PROV-')} & Text.PadStart(Text.From(3 + Number.Mod({item} - 1, 10)), 3, {m_string('0')})"
            ),
            "purpackun": f"Text.From(if Number.Mod({item}, 4) = 0 then 24 else if Number.Mod({item}, 3) = 0 then 12 else 6)",
            "bvolume": f"Text.From(if {category} = 8 then 50 else if Number.Mod({item}, 3) = 0 then 1000 else 750)",
            "u_categoria": f"{m_string('CAT-')} & Text.PadStart(Text.From({category}), 2, {m_string('0')})",
            "u_subcategoria": f"{m_string('Subcategoría ')} & Text.PadStart(Text.From(Number.Mod({item} - 1, 16) + 1), 2, {m_string('0')})",
            "u_pais": m_displacement_country_expression(item),
            "codebars": f"{m_string('750100')} & Text.PadStart(Text.From({item}), 7, {m_string('0')})",
            "propiedad_precio_especial": f"if {item} <= 60 then {m_string('Y')} else {m_string('N')}",
            "createdate": f"DateTime.From(Date.AddDays(#date(2021, 1, 1), Number.Mod({item} * 17, 1095)))",
            "propiedad_producto_prioritario": f"if {item} <= 50 then {m_string('Y')} else {m_string('N')}",
        }
        return values.get(normalized_name)

    if normalized_table == "clientes":
        client = f"(Number.Mod(_ - 1, {DISPLACEMENT_CLIENT_COUNT}) + 1)"
        vendor = f"(Number.Mod({client} - 1, {DISPLACEMENT_VENDOR_COUNT}) + 1)"
        nespresso_vendor = f"(Number.Mod({client} - 1, {DISPLACEMENT_NESPRESSO_VENDOR_COUNT}) + 1)"
        client_name = f"{m_string('Cliente sintético ')} & Text.PadStart(Text.From({client}), 3, {m_string('0')})"
        values = {
            "cardcode": f"{m_string('CLI-')} & Text.PadStart(Text.From({client}), 3, {m_string('0')})",
            "cardname": client_name,
            "slpcode": f"{m_string('VEN-')} & Text.PadStart(Text.From({vendor}), 3, {m_string('0')})",
            "codvendnespresso": f"{m_string('NES-')} & Text.PadStart(Text.From({nespresso_vendor}), 3, {m_string('0')})",
            "nombre_comercial": client_name,
            "aliasname": client_name,
            "cardfname": client_name,
            "propiedad_especial_diageo": f"if Number.Mod({client}, 5) = 0 then {m_string('Y')} else {m_string('N')}",
            "propiedad_especial_pernod": f"if Number.Mod({client}, 7) = 0 then {m_string('Y')} else {m_string('N')}",
            "u_rfc": f"{m_string('RFC')} & Text.PadStart(Text.From({client}), 6, {m_string('0')}) & {m_string('AAA')}",
            "propiedad_precios_especiales": f"if {client} <= 20 then {m_string('Y')} else {m_string('N')}",
            "lictradnum": f"{m_string('RFC')} & Text.PadStart(Text.From({client}), 6, {m_string('0')}) & {m_string('AAA')}",
            "canal_de_venta": m_displacement_channel_expression(client),
        }
        return values.get(normalized_name)

    if normalized_table == "proveedor":
        return {
            "codigoproveedor": (
                f"if _ = 1 then {m_string('PR0095')} else if _ = 2 then {m_string('PM0381')} "
                f"else {m_string('PROV-')} & Text.PadStart(Text.From(_), 3, {m_string('0')})"
            ),
            "nombreproveedor": (
                f"if _ <= 2 then {m_string('Nespresso Sintético')} "
                f"else {m_string('Proveedor sintético ')} & Text.PadStart(Text.From(_), 2, {m_string('0')})"
            ),
        }.get(normalized_name)

    if normalized_table == "vendedor":
        return {
            "slpcode": f"{m_string('VEN-')} & Text.PadStart(Text.From(_), 3, {m_string('0')})",
            "vendedor": f"{m_string('Vendedor ')} & Text.PadStart(Text.From(_), 2, {m_string('0')})",
        }.get(normalized_name)

    if normalized_table == "vendedor_nespresso":
        return {
            "codvendnespresso": f"{m_string('NES-')} & Text.PadStart(Text.From(_), 3, {m_string('0')})",
            "vendedornespresso": f"{m_string('Especialista Nespresso ')} & Text.PadStart(Text.From(_), 2, {m_string('0')})",
        }.get(normalized_name)

    if normalized_table == "almacenes":
        warehouse_key = f"{m_string('ALM-')} & Text.PadStart(Text.From(_), 4, {m_string('0')})"
        warehouse_name = m_displacement_warehouse_name_expression()
        return {
            "codigo_de_almacen_hijo": warehouse_key,
            "almacen_relacionado": warehouse_name,
            "tipo_almacen": f"if _ <= 6 then {m_string('Tienda')} else {m_string('CEDIS')}",
            "u_whs_hana": warehouse_key,
            "almaceneshana_almacen_relacionado": warehouse_name,
            "almacen_relacionado_codigo": warehouse_key,
            "almacen_hijo": warehouse_name,
        }.get(normalized_name.rstrip("_"))

    if normalized_table == "categoria":
        return {
            "u_categoria": f"{m_string('CAT-')} & Text.PadStart(Text.From(_), 2, {m_string('0')})",
            "categoria": m_displacement_category_name_expression("_"),
        }.get(normalized_name)

    if normalized_table == "series":
        return {
            "series": f"{m_string('SER-')} & Text.PadStart(Text.From(_), 2, {m_string('0')})",
            "seriesname": f"{m_string('Serie comercial ')} & Text.PadStart(Text.From(_), 2, {m_string('0')})",
        }.get(normalized_name)

    if normalized_table == "existencias":
        stock_item = f"(Number.Mod(_ - 1, {ARTICLE_COUNT}) + 1)"
        stock_warehouse = f"(Number.IntegerDivide(_ - 1, {ARTICLE_COUNT}) + 1)"
        return {
            "itemcode": f"{m_string('ART-')} & Text.PadStart(Text.From({stock_item}), 3, {m_string('0')})",
            "onhand": f"Number.Round(20 + Number.Mod({stock_item} * 13 + {stock_warehouse} * 29, 480), 0)",
            "whscode": f"{m_string('ALM-')} & Text.PadStart(Text.From({stock_warehouse}), 4, {m_string('0')})",
            "whsname": m_displacement_warehouse_name_expression(stock_warehouse),
        }.get(normalized_name)

    if normalized_table == "z_itemspe" and normalized_name == "cod_sap_texto":
        return m_article_key_expression()

    if normalized_table == "z_productos_prioridad":
        return {
            "codsap": m_article_key_expression(),
            "familia": m_displacement_priority_family_expression(item),
        }.get(normalized_name)

    if normalized_table == "z_lista":
        return {
            "itemcode": m_article_key_expression(),
            "inicio": f"DateTime.From(#date({DISPLACEMENT_START_YEAR}, 1, 1))",
            "fin": "DateTime.From(#date(2026, 12, 31))",
            "comision": f"(2 + Number.Mod({item} * 3, 11))",
        }.get(normalized_name)

    return None


def m_displacement_quantity_expression() -> str:
    item = m_item_index_expression()
    month = f"Number.IntegerDivide(_ - 1, {ARTICLE_COUNT})"
    year = f"Number.IntegerDivide({month}, 12)"
    month_of_year = f"(Number.Mod({month}, 12) + 1)"
    return (
        f"Number.Round(List.Max({{1, "
        f"(if {item} <= 20 then 90 + {item} * 3 "
        f"else if {item} <= 80 then 35 + Number.Mod({item} * 7, 55) "
        f"else 8 + Number.Mod({item} * 5, 28)) * "
        f"(1 + 0.18 * Number.Sin({month_of_year} * 0.523599)) * "
        f"(1 + {year} * 0.055) * "
        f"(1 + 0.055 * Number.Sin({month_of_year} * 0.8 + {year} * 1.3) "
        f"+ 0.025 * Number.Cos({month_of_year} * 1.7 + {year} * 0.6)) * "
        f"(0.9 + Number.Mod({item} * 11 + {month} * 7, 21) / 100)}}), 0)"
    )


def m_displacement_article_name_expression() -> str:
    item = m_item_index_expression()
    category = f"(Number.Mod({item} - 1, {DISPLACEMENT_CATEGORY_COUNT}) + 1)"
    return (
        f"if {category} = 8 then {m_string('CAPS SINTÉTICA ')} & "
        f"(if Number.Mod(Number.IntegerDivide({item}, 8), 2) = 0 then {m_string('C/10 ')} else {m_string('C/50 ')}) & "
        f"Text.PadStart(Text.From({item}), 3, {m_string('0')}) "
        f"else if {category} = 7 then {m_string('MAQ SINTÉTICA ')} & "
        f"Text.PadStart(Text.From({item}), 3, {m_string('0')}) "
        f"else ({m_displacement_category_name_expression(category)}) & {m_string(' ')} & "
        f"Text.PadStart(Text.From({item}), 3, {m_string('0')})"
    )


def m_displacement_category_name_expression(category: str) -> str:
    names = [
        "Vinos",
        "Licores",
        "Destilados",
        "Cervezas",
        "Bebidas sin alcohol",
        "Accesorios",
        "Máquinas",
        "Cápsulas",
    ]
    expression = m_string(names[-1])
    for index in range(len(names) - 1, 0, -1):
        expression = f"if {category} = {index} then {m_string(names[index - 1])} else {expression}"
    return expression


def m_displacement_country_expression(item: str) -> str:
    return (
        f"if Number.Mod({item}, 6) = 0 then {m_string('México')} "
        f"else if Number.Mod({item}, 6) = 1 then {m_string('España')} "
        f"else if Number.Mod({item}, 6) = 2 then {m_string('Francia')} "
        f"else if Number.Mod({item}, 6) = 3 then {m_string('Chile')} "
        f"else if Number.Mod({item}, 6) = 4 then {m_string('Argentina')} else {m_string('Italia')}"
    )


def m_displacement_channel_expression(client: str) -> str:
    return (
        f"if Number.Mod({client}, 5) = 0 then {m_string('E-commerce')} "
        f"else if Number.Mod({client}, 5) = 1 then {m_string('Retail')} "
        f"else if Number.Mod({client}, 5) = 2 then {m_string('Mayorista')} "
        f"else if Number.Mod({client}, 5) = 3 then {m_string('Horeca')} else {m_string('Corporativo')}"
    )


def m_displacement_warehouse_name_expression(warehouse: str = "_") -> str:
    names = ["Matriz", "Norte", "Sur", "Centro", "Occidente", "Oriente", "Bajío", "Pacífico", "Altiplano", "Sureste"]
    expression = m_string(names[-1])
    for index in range(len(names) - 1, 0, -1):
        expression = f"if {warehouse} = {index} then {m_string(names[index - 1])} else {expression}"
    return expression


def m_displacement_priority_family_expression(item: str) -> str:
    return (
        f"if Number.Mod({item}, 4) = 0 then {m_string('Alta rotación')} "
        f"else if Number.Mod({item}, 4) = 1 then {m_string('Estratégico')} "
        f"else if Number.Mod({item}, 4) = 2 then {m_string('Temporada')} else {m_string('Nespresso')}"
    )


def m_inventory_task_value_expression(normalized_name: str, normalized_table: str) -> str | None:
    if normalized_table == "ajustes":
        if normalized_name == "comentario_de_tarea":
            return (
                f"{m_string('Ajuste relacionado con tarea #')} & Text.From(_) & "
                f"{m_string('. Validación de inventario.')}"
            )
        if normalized_name == "comentario_de_ajuste":
            return (
                f"if Number.Mod(_, 3) = 0 then {m_string('Sobrante autorizado')} "
                f"else if Number.Mod(_, 3) = 1 then {m_string('Faltante documentado')} "
                f"else {m_string('Conteo conciliado')}"
            )
        if normalized_name == "docnum":
            return f"{m_string('DOC-')} & Text.PadStart(Text.From(_), 5, {m_string('0')})"
        return None

    if normalized_table != "tareas":
        return None

    task = m_inventory_task_index_expression()
    item = m_inventory_task_item_expression()
    status = m_inventory_task_status_expression()
    task_date = m_inventory_task_date_expression()
    theoretical = m_inventory_task_theoretical_expression()
    physical = m_inventory_task_physical_expression()
    difference = f"({physical} - {theoretical})"

    if normalized_name == "inventario_general":
        return (
            f"if Number.Mod({task}, 5) = 0 then {m_string('INV-GEN-')} & "
            f"Text.PadStart(Text.From({task}), 3, {m_string('0')}) else {m_string('')}"
        )
    if normalized_name == "tarea":
        return task
    if normalized_name == "fecha":
        return task_date
    if normalized_name == "fin_de_tarea":
        duration = f"(20 + Number.Mod({task} * 17, 161))"
        return (
            f"if {status} = 1 or Number.Mod(_ - 1, {INVENTORY_TASK_LINES}) <> 0 then null "
            f"else {task_date} + #duration(0, 0, {duration}, 0)"
        )
    if normalized_name == "creador":
        return (
            f"{m_string('Creador ')} & Text.PadStart(Text.From(Number.Mod({task} - 1, 5) + 1), 2, {m_string('0')})"
        )
    if normalized_name == "auditor":
        return (
            f"if {status} < 3 then {m_string('Pendiente')} else {m_string('Auditor ')} & "
            f"Text.PadStart(Text.From(Number.Mod({task} - 1, 4) + 1), 2, {m_string('0')})"
        )
    if normalized_name == "fecha_de_auditoria":
        return f"if {status} < 3 then null else {task_date} + #duration(Number.Mod({task}, 3) + 1, 0, 0, 0)"
    if normalized_name == "tipo_de_tarea":
        return (
            f"if Number.Mod({task}, 5) = 0 then {m_string('Inventario general')} "
            f"else if Number.Mod({task}, 3) = 0 then {m_string('Auditoría dirigida')} "
            f"else {m_string('Conteo cíclico')}"
        )
    if normalized_name == "contador":
        return m_inventory_task_counter_expression()
    if normalized_name == "estado":
        return (
            f"if {status} = 1 then {m_string('En conteo')} "
            f"else if {status} = 2 then {m_string('Finalizada')} "
            f"else if {status} = 3 then {m_string('Ajustada')} else {m_string('Pendiente de ajuste')}"
        )
    if normalized_name == "comentarios":
        return (
            f"if {difference} = 0 then {m_string('Conteo sin diferencias')} "
            f"else if {difference} > 0 then {m_string('Sobrante documentado')} "
            f"else {m_string('Faltante documentado')}"
        )
    if normalized_name == "ubicacion":
        location = f"((Number.Mod({task} - 1, {WAREHOUSE_COUNT})) * 5 + Number.Mod({item} - 1, 5) + 1)"
        return f"{m_string('UBI-')} & Text.PadStart(Text.From({location}), 3, {m_string('0')})"
    if normalized_name == "sku":
        return f"{m_string('ART-')} & Text.PadStart(Text.From({item}), 3, {m_string('0')})"
    if normalized_name == "codigo_de_barra":
        return f"{m_string('75000000')} & Text.PadStart(Text.From({item}), 5, {m_string('0')})"
    if normalized_name == "descripcion":
        return f"{m_string('Artículo sintético ')} & Text.PadStart(Text.From({item}), 3, {m_string('0')})"
    if normalized_name == "fecha_de_vencimiento":
        return f"DateTime.From(Date.AddMonths(Date.From({task_date}), 6 + Number.Mod({item}, 18)))"
    if normalized_name == "cantidad_teorica":
        return theoretical
    if normalized_name == "cantidad_fisica":
        return physical
    if normalized_name == "diferencia":
        return f"Number.From({difference})"
    if normalized_name == "exactitud":
        return f"Number.Round(List.Max({{0, 1 - Number.Abs({difference}) / {theoretical}}}), 4)"
    if normalized_name == "concepto_de_ajuste":
        return (
            f"if {difference} = 0 then {m_string('Sin ajuste')} "
            f"else if {difference} > 0 then {m_string('Sobrante')} else {m_string('Merma')}"
        )
    if normalized_name == "tipo":
        return (
            f"if {difference} = 0 then {m_string('Sin movimiento')} "
            f"else if {difference} > 0 then {m_string('Entrada')} else {m_string('Salida')}"
        )
    if normalized_name == "zona":
        return (
            f"if Number.Mod({item}, 4) = 0 then {m_string('Zona D')} "
            f"else if Number.Mod({item}, 4) = 1 then {m_string('Zona A')} "
            f"else if Number.Mod({item}, 4) = 2 then {m_string('Zona B')} else {m_string('Zona C')}"
        )
    if normalized_name == "bodega":
        warehouse = f"(Number.Mod({task} - 1, {WAREHOUSE_COUNT}) + 1)"
        return f"{m_string('ALM-')} & Text.PadStart(Text.From({warehouse}), 4, {m_string('0')})"
    if normalized_name == "status":
        return status
    if normalized_name == "repeticion":
        return f"(1 + Number.Mod({task} + {item}, 3))"
    if normalized_name == "status_de_ubicacion":
        return (
            f"if Number.Mod({task} + {item}, 11) = 0 then {m_string('Bloqueada')} "
            f"else if Number.Mod({task} + {item}, 5) = 0 then {m_string('En conteo')} "
            f"else {m_string('Disponible')}"
        )
    return None


def m_inventory_task_index_expression() -> str:
    return f"(Number.IntegerDivide(_ - 1, {INVENTORY_TASK_LINES}) + 1)"


def m_inventory_task_item_expression() -> str:
    return f"(Number.Mod(_ - 1, {ARTICLE_COUNT}) + 1)"


def m_inventory_task_status_expression() -> str:
    task = m_inventory_task_index_expression()
    return (
        f"(if Number.Mod({task}, 5) = 0 then 1 + Number.Mod({task}, 4) "
        f"else 1 + Number.Mod({task}, 3))"
    )


def m_inventory_task_date_expression() -> str:
    task = m_inventory_task_index_expression()
    return (
        f"DateTime.From(Date.AddDays(Date.AddMonths(#date({HISTORY_START_YEAR}, 1, 1), "
        f"Number.Mod({task} - 1, {HISTORY_MONTHS})), Number.Mod({task} * 3, 20)))"
    )


def m_inventory_task_theoretical_expression() -> str:
    task = m_inventory_task_index_expression()
    item = m_inventory_task_item_expression()
    return f"(20 + Number.Mod({item} * 7 + {task} * 3, 180))"


def m_inventory_task_physical_expression() -> str:
    task = m_inventory_task_index_expression()
    item = m_inventory_task_item_expression()
    theoretical = m_inventory_task_theoretical_expression()
    delta = (
        f"(if Number.Mod({item} + {task}, 4) = 0 then 0 "
        f"else Number.Mod({item} * 3 + {task} * 5, 15) - 7)"
    )
    scanned_barcode = (
        f"Number.FromText({m_string('75000000')} & "
        f"Text.PadStart(Text.From({item}), 5, {m_string('0')}))"
    )
    return (
        f"(if Number.Mod(_, 47) = 0 then {scanned_barcode} "
        f"else {theoretical} + {delta})"
    )


def m_inventory_task_counter_expression() -> str:
    task = m_inventory_task_index_expression()
    return (
        f"if {task} <= 16 then {m_string('Contador 01')} "
        f"else if {task} <= 30 then {m_string('Contador 02')} "
        f"else if {task} <= 42 then {m_string('Contador 03')} "
        f"else if {task} <= 52 then {m_string('Contador 04')} "
        f"else if {task} <= 61 then {m_string('Contador 05')} "
        f"else if {task} <= 69 then {m_string('Contador 06')} "
        f"else if {task} <= 75 then {m_string('Contador 07')} "
        f"else {m_string('Contador 08')}"
    )


def m_unit_price_expression() -> str:
    item = m_item_index_expression()
    return f"(65 + Number.Mod({item} * 17, 160))"


def m_projection_demand_expression(
    row_count: int,
    normalized_table: str,
    context_name: str,
) -> str:
    forecast_table = is_forecast_table(normalized_table)
    month_count = PROJECTION_FORECAST_MONTHS if forecast_table else PROJECTION_HISTORY_MONTHS
    month_index = m_month_index_expression(row_count, month_count)
    if forecast_table:
        month_index = f"({PROJECTION_HISTORY_MONTHS} + {month_index})"
    item = m_item_index_expression()
    base = m_item_base_expression()
    noise_width = "9" if forecast_table else "17"
    noise_center = "4" if forecast_table else "8"
    noise_seed = "7" if forecast_table else "11"

    return (
        f"(let item = {item}, month = {month_index}, base = {base}, "
        f"season = 1 + 0.14 * Number.Sin((Number.Mod(month, 12) + 1) * 0.523599) "
        f"+ (if Number.Mod(month, 12) >= 10 then 0.16 else 0) "
        f"- (if Number.Mod(month, 12) = 0 then 0.07 else 0), "
        f"trend = 1 + month * 0.0011, "
        f"noise = 1 + (Number.Mod(item * 17 + month * {noise_seed}, {noise_width}) - {noise_center}) / 100, "
        f"value = base * season * trend * noise in List.Max({{1, value}}))"
    )


def m_base_date_expression(
    normalized_name: str,
    row_count: int,
    normalized_table: str,
    context_name: str,
) -> str:
    date_range = date_range_for_field(normalized_name, normalized_table, context_name)
    start_year, start_month, month_count = date_range
    month_index = m_month_index_expression(row_count, month_count)
    return f"Date.AddMonths(#date({start_year}, {start_month}, 1), {month_index})"


def m_month_index_expression(row_count: int, month_count: int) -> str:
    if row_count == ARTICLE_COUNT * month_count:
        return f"Number.IntegerDivide(_ - 1, {ARTICLE_COUNT})"
    if row_count <= 1 or month_count <= 1:
        return "0"
    return f"Number.Mod(_ - 1, {month_count})"


def date_range_for_field(
    normalized_name: str,
    normalized_table: str,
    normalized_context: str,
) -> tuple[int, int, int]:
    if is_projection_context(normalized_context) and is_generated_date(normalized_name):
        return PROJECTION_GENERATED_YEAR, PROJECTION_GENERATED_MONTH, 1
    if is_projection_context(normalized_context) and is_forecast_date(normalized_name, normalized_table):
        return PROJECTION_FORECAST_START_YEAR, PROJECTION_FORECAST_START_MONTH, PROJECTION_FORECAST_MONTHS
    if is_projection_context(normalized_context):
        return PROJECTION_HISTORY_START_YEAR, PROJECTION_HISTORY_START_MONTH, PROJECTION_HISTORY_MONTHS
    return HISTORY_START_YEAR, 1, HISTORY_MONTHS


def is_projection_context(normalized_context: str) -> bool:
    return "proyeccion" in normalized_context or "forecast" in normalized_context


def is_rotation_context(normalized_context: str) -> bool:
    return "rotacion_de_articulos" in normalized_context


def is_inventory_tasks_context(normalized_context: str) -> bool:
    return "tareas_de_inventario" in normalized_context


def is_displacement_analysis_context(normalized_context: str) -> bool:
    return "analisis_de_desplazamientos" in normalized_context


def is_article_field(normalized_name: str) -> bool:
    compact_name = normalized_name.replace("_", "")
    return (
        "itemcode" in compact_name
        or "articulo" in compact_name
        or "serieid" in compact_name
        or "combinacion" in compact_name
        or compact_name == "codsap"
    )


def is_forecast_table(normalized_table: str) -> bool:
    return any(token in normalized_table for token in ["forecast", "proyeccion", "pronostico"])


def is_forecast_date(normalized_name: str, normalized_table: str) -> bool:
    if is_generated_date(normalized_name):
        return False
    return any(token in normalized_table for token in ["forecast", "proyeccion", "pronostico"])


def is_generated_date(normalized_name: str) -> bool:
    return any(token in normalized_name for token in ["generated_at", "created_at", "fecha_generacion"])


def is_warehouse_field(normalized_name: str, normalized_table: str) -> bool:
    if (
        "whscode" in normalized_name
        or "whs" in normalized_name
        or "almacen" in normalized_name
        or "warehouse" in normalized_name
    ):
        return True
    return normalized_name in {"code", "codigo"} and any(
        token in normalized_table for token in ["almacen", "warehouse", "bodega"]
    )


def is_date_field(normalized_name: str, data_type: str) -> bool:
    if data_type.lower() in {"date", "datetime", "datetimezone"}:
        return True
    return any(token in normalized_name for token in ["fecha", "date", "mes", "ano", "year", "month"])


def normalize_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", ascii_value.lower())


def clean_label(value: str) -> str:
    label = re.sub(r"[_\-]+", " ", value).strip()
    label = re.sub(r"\s+", " ", label)
    return label.title() if label else "Valor"


def power_query_type(data_type: str) -> str:
    dtype = data_type.lower()
    if dtype in {"int64", "int32", "integer"}:
        return "Int64.Type"
    if dtype in {"double", "decimal", "currency", "single"}:
        return "type number"
    if dtype == "date":
        return "type date"
    if dtype == "datetime":
        return "type datetime"
    if dtype == "datetimezone":
        return "type datetimezone"
    if dtype in {"boolean", "bool"}:
        return "type logical"
    return "type text"


def m_field(value: str) -> str:
    return f'#{m_string(value)}'


def m_string(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def replace_logo_images(dest: Path, logo_path: Path) -> int:
    count = 0
    replacement = logo_path.read_bytes() if logo_path.exists() else PLACEHOLDER_PNG
    for path in dest.rglob("*.png"):
        if "logo" not in path.name.lower():
            continue
        path.write_bytes(replacement)
        count += 1
    return count


def redact_text_files(dest: Path, terms: Iterable[str]) -> int:
    regexes = [
        (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "synthetic-host"),
    ]
    for term in terms:
        if term:
            regexes.append((re.compile(re.escape(term), re.IGNORECASE), "SYNTHETIC"))

    count = 0
    for path in iter_text_files(dest):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new_text = text
        for regex, replacement in regexes:
            new_text = regex.sub(replacement, new_text)
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            count += 1
    return count


def scan_findings(dest: Path, portfolio_only: bool = False) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for path in dest.rglob("*"):
        if path.is_file() and path.suffix.lower() in DATA_EXTENSIONS:
            findings.append({"type": "data_payload", "path": str(path.relative_to(dest))})
    for path in iter_text_files(dest):
        relative = path.relative_to(dest)
        if portfolio_only and not any(
            part.endswith((".SemanticModel", ".Report")) for part in relative.parts
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for name, regex in FINDING_PATTERNS.items():
            match = regex.search(text)
            if match:
                findings.append(
                    {
                        "type": name,
                        "path": str(relative),
                        "match": match.group(0)[:80],
                    }
                )
                break
    return findings


def iter_text_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in TEXT_EXTENSIONS:
            yield path


if __name__ == "__main__":
    raise SystemExit(main())
