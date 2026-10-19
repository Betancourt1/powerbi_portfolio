#!/usr/bin/env bash
set -euo pipefail

pbi_cli_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pbi_repo_root="$(cd "${pbi_cli_dir}/../.." && pwd)"
pbi_dotnet_bin="${DOTNET_BIN:-dotnet}"
pbi_smoke_dir="$(mktemp -d /tmp/pbi-cli-smoke.XXXXXX)"
trap 'rm -rf "${pbi_smoke_dir}"' EXIT

"${pbi_dotnet_bin}" build "${pbi_cli_dir}/PbiCli.csproj"
pbi_dll="${pbi_cli_dir}/bin/Debug/net8.0/pbi.dll"

"${pbi_dotnet_bin}" "${pbi_dll}" init \
  --name VentasCLI \
  --output "${pbi_smoke_dir}"

pbi_project="${pbi_smoke_dir}/VentasCLI.pbip"
"${pbi_dotnet_bin}" "${pbi_dll}" add-table \
  --project "${pbi_project}" \
  --name Sales \
  --sql-file "${pbi_cli_dir}/tests/fixtures/sales.sql" \
  --columns-file "${pbi_cli_dir}/tests/fixtures/sales.columns.json" \
  --connector sqlserver \
  --server localhost \
  --database Analytics \
  --mode import

"${pbi_dotnet_bin}" "${pbi_dll}" add-page \
  --project "${pbi_project}" \
  --name Summary

"${pbi_dotnet_bin}" "${pbi_dll}" add-visual \
  --project "${pbi_project}" \
  --page Summary \
  --type card \
  --field Sales.Amount

"${pbi_dotnet_bin}" "${pbi_dll}" add-visual \
  --project "${pbi_project}" \
  --page Summary \
  --type slicer \
  --field Sales.Branch

"${pbi_dotnet_bin}" "${pbi_dll}" add-visual \
  --project "${pbi_project}" \
  --page Summary \
  --type table \
  --field Sales.SaleDate \
  --field Sales.Branch \
  --field Sales.Amount

"${pbi_dotnet_bin}" "${pbi_dll}" add-visual \
  --project "${pbi_project}" \
  --page Summary \
  --type bar \
  --category Sales.Branch \
  --value Sales.Amount \
  --value-kind column

"${pbi_dotnet_bin}" "${pbi_dll}" validate \
  --project "${pbi_project}" \
  --offline

if [[ "${PBI_VALIDATE_ONLINE:-0}" == "1" ]]; then
  "${pbi_dotnet_bin}" "${pbi_dll}" validate \
    --project "${pbi_project}"
fi

(
  cd "${pbi_repo_root}"
  "${pbi_dotnet_bin}" "${pbi_dll}" inspect \
    --project "${pbi_project}" >/dev/null
)

echo "Smoke test passed."
