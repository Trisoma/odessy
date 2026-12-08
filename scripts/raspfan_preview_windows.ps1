# Launch the isolated source preview with one temporary token. Never opens the installed app.
[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$Flutter = 'flutter',
    [ValidateRange(1024, 65535)][int]$Port = 8876,
    [switch]$SimulateServo,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pythonPath = (Get-Command $Python -CommandType Application).Source
$flutterPath = if (-not $CheckOnly) { (Get-Command $Flutter -CommandType Application).Source }
$token = [guid]::NewGuid().ToString('N')
$state = '.verification/raspfan-preview-' + [guid]::NewGuid().ToString('N')
$endpoint = "http://127.0.0.1:$Port"
$logDir = Join-Path $root $state
$service = $null
$priorPath = $env:PYTHONPATH
$priorToken = $env:ODESSY_API_TOKEN
Push-Location -LiteralPath $root
try {
    New-Item -ItemType Directory -Path $logDir | Out-Null
    $env:PYTHONPATH = Join-Path $root 'src'
    $env:ODESSY_API_TOKEN = $token
    $arguments = @('-X', 'utf8', '-B', 'scripts/raspfan_preview.py', '--state-dir', $state, '--port', "$Port")
    if ($SimulateServo) { $arguments += '--simulate-servo' }
    $service = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $root `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir 'service.out.log') `
        -RedirectStandardError (Join-Path $logDir 'service.err.log')
    $inventory = $null
    for ($attempt = 0; $attempt -lt 40 -and -not $service.HasExited; $attempt++) {
        try {
            $inventory = Invoke-RestMethod "$endpoint/v1/preview/devices" -TimeoutSec 1 `
                -Headers @{Authorization = "Bearer $token"}
            if (-not $service.HasExited) { break }
        } catch { Start-Sleep -Milliseconds 250 }
    }
    $raspfan = @($inventory.devices | Where-Object { $_.id -eq 'raspfan' })
    if ($raspfan.Count -ne 1 -or $raspfan[0].simulated -ne $SimulateServo.IsPresent) {
        throw "RaspFan preview did not start in the requested mode. See $logDir\service.err.log."
    }
    if ($SimulateServo) { Write-Host 'Simulation ready. No commands will reach RaspFan.' }
    else { Write-Host 'Real RaspFan preview ready. Launch does not move the mount. Motion requires verified Pi calibration and inline approval.' }
    if (-not $CheckOnly) {
        Set-Location -LiteralPath (Join-Path $root 'apps/desktop')
        & $flutterPath run --no-pub -d windows --target lib/device_preview.dart `
            "--dart-define=ODESSY_DEVICE_PREVIEW_URL=$endpoint" "--dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$token"
        if ($LASTEXITCODE -ne 0) { throw "Flutter preview exited with code $LASTEXITCODE." }
    }
} finally {
    if ($null -ne $service -and -not $service.HasExited) {
        # The cached venv launcher can own a child Python interpreter.
        & taskkill.exe /PID $service.Id /T /F | Out-Null
        $null = $service.WaitForExit(5000)
    }
    $env:PYTHONPATH = $priorPath
    $env:ODESSY_API_TOKEN = $priorToken
    Pop-Location
}
