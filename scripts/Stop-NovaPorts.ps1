<#
.SYNOPSIS
  Force-stops any Nova-owned process currently listening on the given local ports.

.DESCRIPTION
  Used by scripts\windows\Run Nova.bat / scripts\windows\Stop Nova.bat / scripts\windows\Run Nova Desktop.bat to guarantee a
  clean "safe open" (no stale process holding the port from a previous,
  possibly crashed, session) and to provide an explicit "safe close" path.

  Verifies ownership via the process command line before killing (best
  effort -- Win32_Process.CommandLine can be unavailable without elevation,
  in which case it proceeds since 8000/5173 are Nova's own dedicated dev
  ports). A process whose command line is readable and clearly is NOT Nova
  is left alone with a loud warning instead of being killed -- see
  PROBLEM_LOG 2026-07-23 (arbitrary port-kill was part of the restart-race
  root cause).

  Windows' listing can show no listener for a port that accepts connections
  (NovaPortProbe.ps1, #14). On 2026-11-10 that made this script print
  "nothing listening" and stop nothing while the old API kept answering, so
  Reload backend left the old API serving (#1304). An empty listing is now
  believed only after a connection also fails. When the port is open but
  unlisted, the API port's own health answer names the process to stop
  (its pid and its launcher's); any other port is reported and left alone.
  The script exits 1 when a port it was asked to free still answers, and its
  last line says why.

.PARAMETER Ports
  Comma-separated TCP ports to check, e.g. "8000,5173" (default: Nova's API
  port 8000 and Vite dev port 5173). Passed as a single string because
  command-line invocation from .bat files does not reliably preserve
  PowerShell array syntax across the process boundary.

.PARAMETER ApiPort
  The port Nova's API answers on (default 8000). Only this port is asked for
  its health answer when Windows lists no listener: the Vite port forwards
  /api to the API, so its answer would name the wrong process.
#>
param(
    [string]$Ports = "8000,5173",
    [int]$ApiPort = 8000
)

. (Join-Path $PSScriptRoot "NovaPortProbe.ps1")

function Test-NovaOwnedProcess {
    <# Returns $true/$false when the command line was readable, $null when
       ownership could not be verified (no permission / process gone). #>
    param([int]$ProcId)
    try {
        $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $ProcId" -ErrorAction Stop).CommandLine
    } catch {
        return $null
    }
    if (-not $cmd) { return $null }
    return ($cmd -match "run_api\.py" -or $cmd -match "uvicorn" -or $cmd -match "vite")
}

function Get-NovaListedOwnerPids {
    <# The processes Windows lists as listening on the port. Empty does not
       mean closed: see NovaPortProbe.ps1. #>
    param([int]$Port)
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) { return @() }
    return @($conns | Select-Object -ExpandProperty OwningProcess -Unique | Where-Object { $_ -and $_ -ne 0 })
}

function Get-NovaHealthIdentity {
    <# The process the API on this port says it is: its own pid and its
       parent's, from /livez or /api/health. $null when nothing answers with a pid. #>
    param([int]$Port, [int]$TimeoutMs = 3000)
    foreach ($route in @("/livez", "/api/health")) {
        $resp = $null
        try {
            $req = [System.Net.WebRequest]::Create("http://127.0.0.1:${Port}${route}")
            $req.Method = "GET"
            $req.Timeout = $TimeoutMs
            $req.ReadWriteTimeout = $TimeoutMs
            $req.Proxy = $null
            $resp = $req.GetResponse()
            $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
            $body = $reader.ReadToEnd() | ConvertFrom-Json
            $procId = 0
            $parentId = 0
            if ($body.pid) { $procId = [int]$body.pid }
            if ($body.parent_pid) { $parentId = [int]$body.parent_pid }
            if ($procId -gt 0) {
                return [pscustomobject]@{ ProcId = $procId; ParentId = $parentId; Route = $route }
            }
        } catch {
            # no answer, not JSON, or no pid on this route: try the next one
        } finally {
            if ($resp) { $resp.Close() }
        }
    }
    return $null
}

function Stop-NovaProcessTree {
    param([int]$ProcId)
    try {
        # /T kills the whole process tree (uvicorn --reload spawns a child worker).
        $p = Start-Process -FilePath "taskkill.exe" `
            -ArgumentList @("/PID", "$ProcId", "/T", "/F") `
            -WindowStyle Hidden -Wait -PassThru -ErrorAction SilentlyContinue
        $code = if ($null -ne $p) { $p.ExitCode } else { -1 }
        if ($code -eq 0) {
            Write-Host "Nova: taskkill PID $ProcId succeeded (exit 0)"
        } else {
            Write-Host "Nova: taskkill PID $ProcId finished with exit code $code"
        }
    } catch {
        Write-Host "Nova: could not stop PID $ProcId ($_)"
    }
}

function Test-NovaPortStillServed {
    <# After a stop: does the port still answer? On the API port a different
       pid answering is a new API (the watchdog was quick), not the old one. #>
    param([int]$Port, [int]$ApiPort, [int[]]$StoppedPids)
    for ($try = 0; $try -lt 10; $try++) {
        if (-not (Test-NovaPortConnect $Port)) { return $false }
        Start-Sleep -Milliseconds 300
    }
    if ($Port -eq $ApiPort) {
        $who = Get-NovaHealthIdentity $Port
        if ($who -and ($StoppedPids -notcontains $who.ProcId)) { return $false }
    }
    return $true
}

function Stop-NovaPort {
    <# Frees one port. $true when it ends free (or was left to a process that
       is not Nova's, as before); $false when it was asked to stop something
       and the port still answers. #>
    param([int]$Port, [int]$ApiPort = 8000)

    $stopped = @()
    $listed = @(Get-NovaListedOwnerPids $Port)

    if ($listed.Count -eq 0) {
        if (-not (Test-NovaPortConnect $Port)) {
            Write-Host "Nova: port $Port -- nothing listening"
            return $true
        }
        if ($Port -ne $ApiPort) {
            Write-Host "Nova: port $Port accepts a connection but Windows lists no listener, so its process cannot be found -- nothing stopped. Close it by hand."
            return $false
        }
        $who = Get-NovaHealthIdentity $Port
        if (-not $who) {
            Write-Host "Nova: port $Port accepts a connection but Windows lists no listener and nothing there answers /livez or /api/health with its pid -- nothing stopped. Close the old API by hand."
            return $false
        }
        Write-Host "Nova: port $Port -- Windows lists no listener, but the API answers $($who.Route) as PID $($who.ProcId) (parent $($who.ParentId)) -- stopping the process its health answer names"
        # The launcher first (py.exe, or uvicorn's reloader) when it is Nova's own: its tree holds the API.
        if ($who.ParentId -gt 0 -and (Test-NovaOwnedProcess -ProcId $who.ParentId) -eq $true) {
            Write-Host "Nova: stopping the API's Nova launcher (PID $($who.ParentId))"
            Stop-NovaProcessTree -ProcId $who.ParentId
            $stopped += $who.ParentId
        }
        if (Get-Process -Id $who.ProcId -ErrorAction SilentlyContinue) {
            $owned = Test-NovaOwnedProcess -ProcId $who.ProcId
            if ($owned -eq $false) {
                Write-Host "Nova: port $Port answers as PID $($who.ProcId), which does not look like a Nova process -- leaving it alone. Free this port manually if it is blocking Nova."
                return $false
            }
            Write-Host "Nova: stopping the API that answers on port $Port (PID $($who.ProcId))"
            Stop-NovaProcessTree -ProcId $who.ProcId
        }
        $stopped += $who.ProcId
    }

    foreach ($procId in $listed) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        $name = if ($proc) { $proc.ProcessName } else { "unknown" }
        $owned = Test-NovaOwnedProcess -ProcId $procId

        if ($owned -eq $false) {
            Write-Host "Nova: port $Port is held by PID $procId ($name), which does not look like a Nova process -- leaving it alone. Free this port manually if it is blocking Nova."
            continue
        }
        if ($null -eq $owned) {
            Write-Host "Nova: stopping process on port $Port (PID $procId, $name) -- ownership could not be verified, proceeding (dedicated Nova dev port)"
        } else {
            Write-Host "Nova: stopping existing Nova process on port $Port (PID $procId, $name)"
        }
        Stop-NovaProcessTree -ProcId $procId
        $stopped += $procId
    }

    if ($stopped.Count -eq 0) { return $true }
    if (Test-NovaPortStillServed -Port $Port -ApiPort $ApiPort -StoppedPids $stopped) {
        Write-Host "Nova: port $Port STILL answers after stopping PID $($stopped -join ', ') -- the old process is still serving. Close it by hand."
        return $false
    }
    Write-Host "Nova: port $Port is free"
    return $true
}

# Dot-sourced (the tests): the functions only, nothing is stopped.
if ($MyInvocation.InvocationName -eq ".") { return }

$portList = $Ports -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ } | ForEach-Object { [int]$_ }
$failed = $false
foreach ($port in $portList) {
    # Each failure has already said why on its own line (a caller shows the last one).
    if (-not (Stop-NovaPort -Port $port -ApiPort $ApiPort)) { $failed = $true }
}
if ($failed) { exit 1 }
