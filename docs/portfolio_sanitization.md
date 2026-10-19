# Sanitizacion para portafolio Power BI

Este repo contiene dashboards PBIP creados para uso interno. Antes de mostrar o
publicar los disenos, genera una copia sanitizada en vez de editar los archivos
originales.

Si el repositorio completo se publicara, convierte directamente todos los
proyectos a fuentes sinteticas y elimina los scripts historicos de consultas:

```powershell
C:\Users\fbetancourt\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe tools\sanitize_powerbi_portfolio.py --in-place --check --report tmp\public_sanitization_report.json
```

## Comando recomendado

```powershell
C:\Users\fbetancourt\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe tools\sanitize_powerbi_portfolio.py --clean --check
```

Salida por defecto:

```text
dist\portfolio_sanitized
dist\portfolio_sanitized\_sanitize_report.json
```

## Que hace

- Copia solo archivos versionados con `git ls-files`.
- Excluye payloads de datos comunes: `*.xlsx`, `*.csv`, `*.pbix`, `*.abf`, etc.
- Omite carpetas internas de soporte como `tools`, `docs`, `skills` y
  `TMDLScripts`.
- Reemplaza particiones Power Query `m` en TMDL por tablas sinteticas con las
  mismas columnas importadas.
- Genera las filas con expresiones compactas de Power Query, no con miles de
  registros embebidos, para evitar el limite de 10 MB por consulta en Desktop.
- Genera llaves sinteticas unicas por fila para no romper relaciones
  many-to-one al refrescar el modelo.
- Usa siempre 100 articulos, 10 almacenes y 3 anos de historico sintetico
  cuando esas columnas existen en el modelo.
- En dashboards de proyecciones, los desplazamientos van de enero 2012 a junio
  2026, y las proyecciones cubren nueve meses, de julio 2026 a marzo 2027.
- En proyecciones, cada articulo recibe una serie mensual historica y una
  serie mensual proyectada para que los visuales no queden con puntos aislados.
- La demanda sintetica de proyecciones usa niveles por articulo, estacionalidad,
  tendencia suave y bandas de prediccion para evitar rampas artificiales.
- Reemplaza expresiones Power Query compartidas por placeholders sinteticos.
- Reemplaza logos PNG por `assets/portfolio_fictitious_logo.png`, un logo
  ficticio generado para portafolio.
- Neutraliza conexiones externas `byConnection` en `.pbir`.
- Escanea la copia final buscando conectores, IPs, rutas o terminos internos
  obvios.

## Terminos adicionales

Si hay nombres de clientes, sucursales, marcas internas o cualquier literal que
no deba publicarse, pasalos como reglas de redaccion:

```powershell
C:\Users\fbetancourt\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe tools\sanitize_powerbi_portfolio.py --clean --check --redact-term "Cliente Real" --redact-term "Sucursal Interna"
```

## Publicacion

Publica la carpeta generada, no el repo de trabajo. Si el reporte JSON muestra
`findings`, revisa esos archivos antes de subirlos.
