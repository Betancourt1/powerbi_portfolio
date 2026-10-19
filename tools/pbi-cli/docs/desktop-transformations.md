# Transformaciones de Power BI Desktop

La CLI reproduce operaciones sobre PBIP, TMDL y PBIR a partir de cambios observables en archivos. No intenta invocar acciones privadas de la interfaz de Desktop.

## Método de investigación

Para incorporar una operación nueva:

1. Guardar un PBIP mínimo como `before`.
2. Ejecutar una sola acción en Power BI Desktop.
3. Guardar el resultado como `after`.
4. Comparar el árbol de archivos y el contenido JSON/TMDL.
5. Separar propiedades obligatorias de identificadores, orden y formato incidentales.
6. Implementar la transformación mediante TOM o `System.Text.Json`.
7. Generar un proyecto nuevo con la CLI.
8. Abrirlo y guardarlo en Desktop.
9. Comparar el round-trip y conservar el caso como fixture.

## Operaciones cubiertas

| Operación | Archivos modificados por la CLI |
| --- | --- |
| Inicializar proyecto | `.pbip`, `definition.pbir`, `definition.pbism`, `.platform`, `definition/**` |
| Agregar tabla SQL | `model.tmdl`, `tables/<tabla>.tmdl` |
| Agregar página | `pages/pages.json`, `pages/<id>/page.json` |
| Agregar visual | `pages/<id>/visuals/<id>/visual.json` |
| Validar | No modifica archivos |

## Propiedades estables

- El `$schema` declarado por cada JSON.
- La versión del descriptor PBIR.
- El `compatibilityLevel` del modelo.
- Los nombres de tabla, columna y medida usados por bindings.
- Los identificadores de página y visual después de crearlos.

## Propiedades no comparables byte por byte

- GUID y `lineageTag` nuevos.
- Identificadores de página y visual generados al crear objetos.
- Orden y formato normalizados por Desktop o `TmdlSerializer`.
- Metadata local dentro de `.pbi/`.

El criterio de aceptación es equivalencia estructural y apertura correcta, no igualdad textual con el archivo generado por Desktop.
