# Power BI CLI

CLI mínima para generar y modificar proyectos Power BI en formato PBIP.

## Perfil soportado

- .NET 8
- PBIP properties `1.0`
- `definition.pbir` `4.0`
- PBIR report `3.0.0`
- PBIR page `2.0.0`
- PBIR visual container `2.2.0`
- Semantic model properties `4.2`
- TMDL compatibility level `1600` por defecto
- `Microsoft.AnalysisServices` `19.113.2`

Los perfiles están escritos explícitamente en los archivos generados. Una versión futura debe agregarse como un perfil nuevo antes de cambiar estos valores.

## Compilación

```bash
dotnet build tools/pbi-cli/PbiCli.csproj
```

## Flujo SQL a PBIP

```bash
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll init \
  --name Ventas \
  --output /ruta/Ventas

dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll add-table \
  --project /ruta/Ventas/Ventas.pbip \
  --name Sales \
  --sql-file ventas.sql \
  --columns-file ventas.columns.json \
  --connector sqlserver \
  --server sql.example.local \
  --database Analytics \
  --mode import
```

El archivo de columnas contiene la metadata que no puede inferirse de un `.sql` sin ejecutar la consulta:

```json
[
  { "name": "SaleDate", "type": "dateTime", "source": "SaleDate", "nullable": false },
  { "name": "Amount", "type": "decimal", "source": "Amount", "formatString": "#,0.00" }
]
```

Tipos soportados: `string`, `int64`, `double`, `decimal`, `dateTime`, `boolean` y `binary`. Conectores iniciales: `sqlserver` y `hana`. Modos: `import` y `directQuery`.

## Reporte

```bash
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll add-page \
  --project /ruta/Ventas/Ventas.pbip \
  --name Summary

dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll add-visual \
  --project /ruta/Ventas/Ventas.pbip \
  --page Summary \
  --type table \
  --field Sales.SaleDate \
  --field Sales.Amount
```

Los visuales iniciales son `card`, `slicer`, `table` y `bar`. `bar` usa `--category`, `--value` y opcionalmente `--value-kind column|measure`.

## Validación e inspección

```bash
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll validate --project /ruta/Ventas/Ventas.pbip
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll validate --project /ruta/Ventas/Ventas.pbip --offline
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll inspect --project /ruta/Ventas/Ventas.pbip
```

La validación comprueba UTF-8 sin BOM, archivos requeridos, JSON Schema, deserialización TMDL, páginas y referencias de visuales. `--offline` omite la descarga de esquemas pero conserva las demás comprobaciones.

`inspect` reutiliza `skills/pbip-dashboard-context/scripts/powerbi_dashboard_context.py`.

## Power BI Desktop

```bash
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll desktop --action manifest
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll desktop --action reload
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll desktop --action reload --model
```

Estos comandos reutilizan el Bridge de la skill. Deben ejecutarse en Windows con el proyecto abierto en Power BI Desktop. Una recarga confirma que Desktop recibió los archivos; no sustituye una actualización de datos.

## Consultas DAX

`query` y `dax` son alias. Ambos ejecutan una consulta contra el modelo local abierto en Power BI Desktop:

```powershell
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll query --file .\consulta.dax
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll query --file .\consulta.dax --format json

$dax = 'EVALUATE ROW ( \"Filas\", COUNTROWS ( ''Ventas'' ) )'
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll dax --query $dax
```

La salida predeterminada es tabular, separada por tabuladores. `--format json` escribe un arreglo JSON. Si hay más de un modelo local abierto, indique `--port`; `--database` permite seleccionar el catálogo explícitamente. `--timeout` controla el límite de ejecución en segundos y vale `120` de forma predeterminada.

## Actualización del modelo local

`refresh` actualiza completamente el único modelo abierto en Power BI Desktop sin automatizar la interfaz:

```powershell
dotnet tools/pbi-cli/bin/Debug/net8.0/pbi.dll refresh
```

Si hay más de un modelo abierto, use `--port`; `--database` permite seleccionar el catálogo explícitamente.

## Prueba integral

```bash
DOTNET_BIN=/ruta/a/dotnet tools/pbi-cli/tests/smoke.sh
```

La prueba crea un proyecto temporal, agrega una consulta SQL, una página, cuatro visuales y ejecuta validación e inspección.

El protocolo para estudiar nuevas operaciones está en [docs/desktop-transformations.md](docs/desktop-transformations.md).
