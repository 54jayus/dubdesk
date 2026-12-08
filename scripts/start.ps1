# 启动服务端（同时托管 Web 客户端）
# 用法：.\scripts\start.ps1 [-Port 8000] [-Dev] [-NoAuth] [-NoBuild]
# 启动前会检查前端代码，比构建结果新就自动重新构建（-NoBuild 跳过）
param(
    [int]$Port = 8000,
    [switch]$Dev,
    [switch]$NoAuth,
    [switch]$NoBuild
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "backend")

# 前端代码比构建结果新（拉了新代码、改了页面）时自动重新构建，避免网页还是旧版。
# 构建失败不影响启动：继续用旧的构建结果，并给出提示。用 -NoBuild 跳过。
function Update-WebClient {
    # npm 会往 stderr 打提示；Windows PowerShell 在 Stop 下会把它当成错误，这里只看退出代码
    $ErrorActionPreference = "Continue"
    $web = Join-Path $Root "frontend"
    $dist = Join-Path $web "dist\index.html"
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        if (-not (Test-Path $dist)) { Write-Warning "未找到 Node.js，也没有构建好的网页，只能访问 API。" }
        return
    }
    $sources = @(Get-ChildItem -Path (Join-Path $web "src"), (Join-Path $web "public") -Recurse -File -ErrorAction SilentlyContinue)
    $sources += @(Get-ChildItem -Path $web -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in @("index.html", "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json") })
    $newest = ($sources | Measure-Object -Property LastWriteTime -Maximum).Maximum
    if ((Test-Path $dist) -and $newest -and $newest -le (Get-Item $dist).LastWriteTime) { return }

    Write-Host "==> 前端代码有更新，重新构建网页……" -ForegroundColor Cyan
    Push-Location $web
    try {
        # 依赖有变化（或还没装）时先安装
        $lock = Join-Path $web "package-lock.json"
        $installed = Join-Path $web "node_modules\.package-lock.json"
        if (-not (Test-Path $installed) -or (Get-Item $lock).LastWriteTime -gt (Get-Item $installed).LastWriteTime) {
            npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw "npm ci 失败" }
        }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build 失败" }
        Write-Host "网页已更新" -ForegroundColor Green
    } catch {
        Write-Warning "网页构建失败（$_），继续用上次构建的版本启动。可在 frontend 目录运行 npm run build 查看原因。"
    } finally {
        Pop-Location
    }
}
if (-not $NoBuild) { Update-WebClient }

$bindHost = "0.0.0.0"
if ($NoAuth) {
    $env:DEV_NO_AUTH = "true"
    $bindHost = "127.0.0.1"
    Write-Host "调试模式：已开启免口令访问（仅监听 127.0.0.1，不影响已保存的正式口令）" -ForegroundColor Yellow
}

$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Select-Object -ExpandProperty IPAddress
Write-Host "服务地址：" -ForegroundColor Cyan
Write-Host "  本机    http://127.0.0.1:$Port"
if (-not $NoAuth) {
    foreach ($ip in $ips) { Write-Host "  局域网  http://${ip}:$Port" }
}
Write-Host "  API 文档 http://127.0.0.1:$Port/docs"

$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", $bindHost, "--port", "$Port")
if ($Dev) { $uvicornArgs += "--reload" }
& .\.venv\Scripts\python.exe @uvicornArgs
# 把退出代码传出去：服务异常退出时，任务计划程序才会按「失败」自动重启
exit $LASTEXITCODE
