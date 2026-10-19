# Automatizacion sostenible de Power BI Desktop

## Metodo principal

Usar Computer Use para controlar la sesion interactiva real de Windows. Este
metodo no necesita un proceso relay, una tarea programada ni acceso directo al
pipe desde `CodexSandboxOnline`.

Flujo verificado con `Almacen\Proyecciones\Proyecciones.pbip`:

1. Abrir el `.pbip` por su ruta absoluta mediante la asociacion registrada de
   Windows. Esto inicia Power BI Desktop en la sesion de `VAM\fbetancourt`.
2. Enumerar las aplicaciones con Computer Use y seleccionar exactamente la
   ventana de Power BI cuyo titulo coincide con el proyecto.
3. Capturar el estado de la ventana para comprobar errores, visuales y modales.
4. Si aparece el aviso de tablas incompletas, pulsar `Actualizar ahora`. Las
   consultas del portafolio son sinteticas y locales.
5. Esperar a que termine la carga y comprobar visualmente ambas vistas, los
   filtros y las tablas.

Si el proyecto ya esta abierto y la definicion cambia en disco, abrir otra
instancia del mismo `.pbip` permite validar la version nueva sin descartar los
cambios no guardados de la ventana anterior.

## Diagnostico de consultas M

Power BI Desktop incluye su propio parser en
`Microsoft.MashupEngine.dll`. Para aislar errores de sintaxis antes de abrir el
proyecto:

1. Localizar la carpeta `bin` de la version instalada de Power BI Desktop.
2. Copiar temporalmente `Microsoft.MashupEngine.dll` y sus dependencias a
   `tmp`; no se versionan.
3. Usar `Microsoft.Mashup.Engine1.Engine.Instance` para tokenizar y analizar
   cada expresion M de las particiones TMDL.
4. Corregir cualquier expresion que produzca errores antes de volver a abrir el
   PBIP.

Este procedimiento detecto que la tabla `Condiciones` usaba una forma de
`#table` incompatible con el motor instalado. La forma validada es:

```powerquery
#table(
    {"Condiciones"},
    {{"Ninguno"}, {"Incluir comprometido"}, {"Incluir pendiente por recibir"}}
)
```

## Relay anterior

`tools\powerbi_desktop_relay.ps1` queda deshabilitado. Su modo `serve` termina
inmediatamente para que la tarea antigua no deje un proceso residente. El modo
`uninstall` se conserva por si se desea retirar la tarea programada.
