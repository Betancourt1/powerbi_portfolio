import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


BRIDGE_CLIENT = r'''
param(
    [string]$Method = "__auto_reload__",
    [string]$ArgsJson = "{}",
    [string]$ClientName = "Codex PBIP Dashboard Context"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-Frame {
    param(
        [Parameter(Mandatory)] [System.IO.Stream]$Stream,
        [Parameter(Mandatory)] $Payload
    )
    $json = $Payload | ConvertTo-Json -Depth 20 -Compress
    $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $headerBytes = [System.Text.Encoding]::ASCII.GetBytes("Content-Length: $($bodyBytes.Length)`r`n`r`n")
    $Stream.Write($headerBytes, 0, $headerBytes.Length)
    $Stream.Write($bodyBytes, 0, $bodyBytes.Length)
    $Stream.Flush()
}

function Read-Frame {
    param([Parameter(Mandatory)] [System.IO.Stream]$Stream)
    $header = ""
    while (-not $header.EndsWith("`r`n`r`n")) {
        $b = $Stream.ReadByte()
        if ($b -eq -1) { throw "Connection closed before headers were read." }
        $header += [char]$b
    }
    if ($header -notmatch "Content-Length:\s*(\d+)") {
        throw "Response is missing the Content-Length header."
    }
    $contentLength = [int]$Matches[1]
    $bodyBytes = New-Object byte[] $contentLength
    $offset = 0
    while ($offset -lt $contentLength) {
        $read = $Stream.Read($bodyBytes, $offset, $contentLength - $offset)
        if ($read -eq 0) { throw "Connection closed before the response body was fully read." }
        $offset += $read
    }
    $json = [System.Text.Encoding]::UTF8.GetString($bodyBytes)
    return $json | ConvertFrom-Json
}

$script:nextRequestId = 0
function Invoke-BridgeMethod {
    param(
        [Parameter(Mandatory)] [System.IO.Stream]$Pipe,
        [Parameter(Mandatory)] [string]$MethodName,
        [hashtable]$Arguments = @{}
    )
    $script:nextRequestId++
    $request = @{
        jsonrpc = "2.0"
        id = $script:nextRequestId
        method = $MethodName
        params = @{ args = $Arguments }
    }
    Write-Frame -Stream $Pipe -Payload $request
    return Read-Frame -Stream $Pipe
}

function ConvertTo-HashtableTree {
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [System.Collections.IDictionary]) {
        $result = @{}
        foreach ($key in $Value.Keys) { $result[$key] = ConvertTo-HashtableTree -Value $Value[$key] }
        return $result
    }
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $result = @{}
        foreach ($p in $Value.PSObject.Properties) { $result[$p.Name] = ConvertTo-HashtableTree -Value $p.Value }
        return $result
    }
    if ($Value -is [System.Collections.IEnumerable] -and -not ($Value -is [string])) {
        return @($Value | ForEach-Object { ConvertTo-HashtableTree -Value $_ })
    }
    return $Value
}

function Find-MethodNames {
    param($Value)
    $found = New-Object System.Collections.Generic.List[string]
    function Visit($Node) {
        if ($null -eq $Node) { return }
        if ($Node -is [string]) {
            if ($Node -match "^[a-zA-Z0-9_.-]+$") { $found.Add($Node) }
            return
        }
        if ($Node -is [System.Collections.IDictionary]) {
            foreach ($key in $Node.Keys) { Visit $Node[$key] }
            return
        }
        if ($Node -is [System.Management.Automation.PSCustomObject]) {
            foreach ($p in $Node.PSObject.Properties) {
                if ($p.Name -match "^(name|method|id)$" -and $p.Value -is [string]) {
                    $found.Add($p.Value)
                }
                Visit $p.Value
            }
            return
        }
        if ($Node -is [System.Collections.IEnumerable]) {
            foreach ($item in $Node) { Visit $item }
        }
    }
    Visit $Value
    return $found | Sort-Object -Unique
}

$desktop = Get-Process -Name "PBIDesktop" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $desktop) {
    Write-Error "Power BI Desktop is not running. Open the PBIP/PBIR report in Power BI Desktop first."
    exit 2
}

$pipeName = "pbi-desktop-bridge-$($desktop.Id)"

$pipe = $null
try {
    $pipe = New-Object System.IO.Pipes.NamedPipeClientStream(".", $pipeName, [System.IO.Pipes.PipeDirection]::InOut)
    $pipe.Connect(5000)

    $manifestResponse = Invoke-BridgeMethod -Pipe $pipe -MethodName "bridge.manifest"
    if ($manifestResponse.PSObject.Properties.Name -contains "error") {
        $manifestResponse | ConvertTo-Json -Depth 20
        exit 4
    }

    if ($Method -eq "__manifest__") {
        $manifestResponse.result | ConvertTo-Json -Depth 20
        exit 0
    }

    $methodToCall = $Method
    if ($Method -eq "__auto_reload__") {
        $methodToCall = Find-MethodNames $manifestResponse.result |
            Where-Object { $_ -match "(?i)reload|refresh" } |
            Select-Object -First 1
        if (-not $methodToCall) {
            Write-Error "No reload/refresh-like method was found in bridge.manifest. Run with --manifest to inspect supported methods for this Power BI Desktop version."
            exit 5
        }
    }

    $arguments = ConvertTo-HashtableTree -Value ($ArgsJson | ConvertFrom-Json)
    if ($Method -eq "__auto_reload__" -and $methodToCall -eq "file.reload/v1" -and -not $arguments.ContainsKey("reloadModelDefinition")) {
        $arguments["reloadModelDefinition"] = $false
    }
    $response = Invoke-BridgeMethod -Pipe $pipe -MethodName $methodToCall -Arguments $arguments
    if ($response.PSObject.Properties.Name -contains "error") {
        $response | ConvertTo-Json -Depth 20
        exit 6
    }

    [ordered]@{
        processId = $desktop.Id
        pipeName = $pipeName
        method = $methodToCall
        result = $response.result
    } | ConvertTo-Json -Depth 20
}
catch {
    Write-Error "Could not connect to Power BI Desktop Bridge '$pipeName' for PID $($desktop.Id): $($_.Exception.Message). In Power BI Desktop enable: File > Options and Settings > Options > Preview Features > Enable external tool access to Power BI Desktop through secure local APIs."
    exit 3
}
finally {
    if ($pipe) { $pipe.Dispose() }
}
'''


def run_bridge(method: str, args_json: str) -> subprocess.CompletedProcess:
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
        handle.write(BRIDGE_CLIENT)
        script_path = handle.name

    try:
        return subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                script_path,
                "-Method",
                method,
                "-ArgsJson",
                args_json,
            ],
            check=False,
            text=True,
            capture_output=True,
        )
    finally:
        Path(script_path).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Call the Power BI Desktop Bridge for the open PBIP/PBIR report."
    )
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="Alias for --manifest; checks that Power BI Desktop Bridge is reachable.",
    )
    parser.add_argument(
        "--manifest",
        action="store_true",
        help="Print bridge.manifest and exit.",
    )
    parser.add_argument(
        "--method",
        default="__auto_reload__",
        help="Bridge method to call. Default auto-selects a reload/refresh-like method from bridge.manifest.",
    )
    parser.add_argument(
        "--args-json",
        default="{}",
        help="JSON object passed as params.args to the bridge method. For file.reload/v1, use {\"reloadModelDefinition\":true} to reapply TMDL/model changes.",
    )
    args = parser.parse_args()

    method = "__manifest__" if args.manifest or args.diagnose else args.method
    result = run_bridge(method, args.args_json)
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

