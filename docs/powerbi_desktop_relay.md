# Relay de Power BI Desktop (fallback)

El metodo recomendado y verificado es Computer Use, documentado en
`docs\powerbi_desktop_automation.md`. El relay queda deshabilitado; si la tarea
programada instalada intenta ejecutarlo en un futuro inicio de sesion, el
script registra el aviso y termina inmediatamente, sin dejar un proceso
residente.

Power BI Desktop protege su bridge local con la identidad de Windows de la
sesion que abrio el informe. En este equipo, Power BI corre como
`BI-2\fbetancourt`, mientras que Codex ejecuta comandos como
`BI-2\CodexSandboxOnline`; por eso el acceso directo al pipe devuelve
`Acceso denegado` aunque la opcion de API segura este habilitada.

`tools\powerbi_desktop_relay.ps1` resuelve esa separacion sin exponer un
puerto de red ni aceptar comandos arbitrarios:

1. Una tarea interactiva de `fbetancourt` mantiene el relay activo.
2. Codex escribe una solicitud local limitada a `reload-model` en `tmp`.
3. Si el PBIP solicitado no esta abierto, el relay lo inicia dentro de la
   sesion interactiva correcta.
4. El relay usa el helper PBIP para llamar `bridge.manifest` y despues
   `file.reload/v1` con `reloadModelDefinition: true`.
5. El resultado vuelve a `tmp`; la solicitud se elimina.

## Instalacion unica

Ejecuta esto una vez desde una PowerShell normal de `VAM\fbetancourt`:

```powershell
powershell -ExecutionPolicy Bypass -File tools\powerbi_desktop_relay.ps1 -Mode install
```

Esto crea `Codex-PowerBI-Desktop-Relay`, una tarea limitada a la sesion
interactiva actual: no guarda contrasena, no se ejecuta si el usuario no inicio
sesion y no se eleva. La tarea se inicia de inmediato y se reinicia en los
inicios de sesion posteriores.

Para solicitar una recarga desde el repositorio:

```powershell
powershell -ExecutionPolicy Bypass -File tools\powerbi_desktop_relay.ps1 -Mode request
```

La respuesta queda en `tmp\powerbi-desktop-reload.response.json`. El relay
solo procesa `reload-model`; no acepta nombres de metodos ni argumentos desde
el archivo de solicitud.

Para eliminarlo:

```powershell
powershell -ExecutionPolicy Bypass -File tools\powerbi_desktop_relay.ps1 -Mode uninstall
```
