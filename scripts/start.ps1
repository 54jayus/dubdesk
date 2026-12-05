# 启动服务端（同时托管 Web 客户端）
# 用法：.\scripts\start.ps1 [-Port 8000] [-Dev]
param(
    [int]$Port = 8000,
    [switch]$Dev
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "backend")

$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Select-Object -ExpandProperty IPAddress
Write-Host "服务地址：" -ForegroundColor Cyan
Write-Host "  本机    http://127.0.0.1:$Port"
foreach ($ip in $ips) { Write-Host "  局域网  http://${ip}:$Port" }
Write-Host "  API 文档 http://127.0.0.1:$Port/docs"

$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$Port")
if ($Dev) { $uvicornArgs += "--reload" }
& .\.venv\Scripts\python.exe @uvicornArgs
# 把退出代码传出去：服务异常退出时，任务计划程序才会按「失败」自动重启
exit $LASTEXITCODE
