# Windows PowerShell 5.1 / PowerShell 7
param(
    [ValidateSet("dev", "prod")]
    [string]$Mode = "dev",
    [ValidateRange(1,65535)]
    [int]$Port = 8000,
    [switch]$OpenBrowser
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$Base = "http://127.0.0.1:$Port"
$Vite = $null
$BrowserJob = $null

function Test-NovaPilot {
    try {
        $health = Invoke-RestMethod "$Base/api/v1/system/health" -TimeoutSec 2
        return ($health.service -eq "NovaPilot" -and $health.status -eq "ok")
    } catch { return $false }
}
function Test-ListeningPort([int]$Number) {
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    return [bool]($listeners | Where-Object { $_.Port -eq $Number })
}

if ($Mode -eq "dev" -and $Port -ne 8000) {
    throw "开发模式的 Vite 代理使用 8000。指定其他端口请使用 -Mode prod。"
}
$Running = Test-ListeningPort $Port
if ($Running -and -not (Test-NovaPilot)) {
    throw "端口 $Port 已被其他服务占用，可使用 -Mode prod -Port 8010。"
}
if ($Running -and $Mode -eq "prod") {
    Write-Host "NovaPilot 已在 $Base 运行。修改代码或配置后请先重启服务。"
    if ($OpenBrowser) { Start-Process $Base }
    exit 0
}
if ($Mode -eq "dev" -and (Test-ListeningPort 5173)) {
    throw "端口 5173 已被占用，请检查 http://localhost:5173 或关闭冲突的进程。"
}

$EnvFile = Join-Path $Root ".env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Copy-Item -LiteralPath (Join-Path $Root ".env.example") -Destination $EnvFile
    Write-Warning "已生成 .env。请填写 LLM_API_KEY 后重启，以启用模型。"
}
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw "请先安装带 npm 的 Node.js LTS。"
}

Push-Location $Backend
try {
    $env:PYTHONUTF8 = "1"
    if (-not $Running) {
        if (Get-Command uv -ErrorAction SilentlyContinue) {
            & uv sync --locked --extra dev --inexact
            if ($LASTEXITCODE -ne 0) { throw "后端依赖同步失败，请检查 Python 和 uv。" }
        } elseif (-not (Test-Path -LiteralPath $Python)) {
            throw "请先安装 uv，用于创建 backend\.venv。"
        }
        if (-not (Test-Path -LiteralPath $Python)) { throw "未找到 $Python" }
    }
    Push-Location $Frontend
    try {
        if (-not (Test-Path -LiteralPath "node_modules\vite\bin\vite.js") -or
            -not (Test-Path -LiteralPath "node_modules\typescript\bin\tsc")) {
            & npm.cmd ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw "前端依赖安装失败。" }
        }
        if ($Mode -eq "prod") {
            & npm.cmd run build
            if ($LASTEXITCODE -ne 0) { throw "前端构建失败。" }
            $Address = $Base
        } else {
            $Vite = Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList @(
                "node_modules/vite/bin/vite.js", "--port", "5173", "--strictPort"
            ) -WorkingDirectory $Frontend -PassThru -WindowStyle Hidden
            $Address = "http://localhost:5173"
            for ($i = 0; $i -lt 60 -and -not (Test-ListeningPort 5173); $i++) {
                if ($Vite.HasExited) { throw "Vite 启动失败，请检查前端依赖。" }
                Start-Sleep -Milliseconds 250
            }
            if (-not (Test-ListeningPort 5173)) { throw "Vite 启动超时。" }
        }
    } finally { Pop-Location }

    Write-Host "NovaPilot 访问地址 $Address"
    Write-Host "请保持此窗口打开，按 Ctrl+C 停止。"
    if ($OpenBrowser) {
        $BrowserJob = Start-Job -ArgumentList $Address -ScriptBlock {
            param($Url)
            for ($i = 0; $i -lt 45; $i++) {
                try {
                    $health = Invoke-RestMethod "$Url/api/v1/system/health" -TimeoutSec 2
                    if ($health.service -eq "NovaPilot") {
                        Start-Process $Url
                        return
                    }
                } catch {}
                Start-Sleep -Seconds 1
            }
        }
    }
    if ($Running) {
        Write-Host "复用现有后端 $Base，本窗口只管理 Vite，后端热重载需要单独重启。"
        $Vite.WaitForExit()
    } else {
        $ServerArgs = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port")
        if ($Mode -eq "dev") { $ServerArgs += "--reload" }
        & $Python @ServerArgs
        if ($LASTEXITCODE -ne 0) { throw "后端已停止，请查看上方报错。" }
    }
} finally {
    if ($Vite -and -not $Vite.HasExited) { Stop-Process -Id $Vite.Id }
    if ($BrowserJob) { Remove-Job -Job $BrowserJob -Force }
    Pop-Location
}
