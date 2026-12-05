# 服务端安装脚本（Windows PowerShell）
# 用法：在仓库根目录运行
#   .\scripts\install.ps1                  安装服务与 Web 客户端
#   .\scripts\install.ps1 -WithAsr         同时安装 ASR 回检环境（FunASR，CPU 版，约 2 GB）
#   .\scripts\install.ps1 -WithAsr -AsrDir E:\models\funasr
param(
    [switch]$WithAsr,
    [string]$AsrDir = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Invoke-Native {
    param([string]$What, [scriptblock]$Command)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What 失败（退出代码 $LASTEXITCODE）" }
}

# 设置 backend\.env 中的一项：替换已有（含注释掉的）那一行，没有就追加
function Set-EnvValue {
    param([string]$Key, [string]$Value)
    $path = Join-Path $Root "backend\.env"
    $lines = @(Get-Content $path -Encoding UTF8)
    $done = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if (-not $done -and $lines[$i] -match "^\s*#?\s*$Key=") {
            $lines[$i] = "$Key=$Value"
            $done = $true
        }
    }
    if (-not $done) { $lines += "$Key=$Value" }
    [IO.File]::WriteAllLines($path, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
}

if ($Root -match '[^\x00-\x7F]' -or $Root -match ' ') {
    Write-Warning "当前路径包含中文或空格：$Root。部分模型工具可能出错，正式部署建议放在如 D:\apps\dubdesk 的路径。"
}

Write-Host "==> 创建 Python 虚拟环境" -ForegroundColor Cyan
if (-not (Test-Path "backend\.venv")) { python -m venv backend\.venv }
& backend\.venv\Scripts\python.exe -m pip install --upgrade pip -q
& backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -q

if (-not (Test-Path "backend\.env")) {
    Copy-Item backend\.env.example backend\.env
    # 随机生成访问口令，避免不设口令或使用众所周知的默认值
    $Token = & backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(12))"
    Set-EnvValue APP_ACCESS_TOKEN $Token
    Write-Host "已生成 backend\.env，访问口令：$Token（可在 backend\.env 的 APP_ACCESS_TOKEN 修改）" -ForegroundColor Yellow
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Warning "未找到 ffmpeg，音频转换与导出将不可用。请安装后加入 PATH。"
}

if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "==> 构建 Web 客户端" -ForegroundColor Cyan
    Push-Location frontend
    npm ci
    npm run build
    Pop-Location
} else {
    Write-Warning "未找到 Node.js，跳过 Web 客户端构建。"
}

if ($WithAsr) {
    # 自动质检的 ASR 回检：独立环境，CPU 版 PyTorch + FunASR，不改系统 Python。说明见 docs\engines\funasr.md
    if (-not $AsrDir) { $AsrDir = Join-Path (Split-Path -Qualifier $Root) "tts-models\funasr" }
    # uv 官方安装器默认放在 %USERPROFILE%\.local\bin，那里未必在 PATH 中
    $Uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
    $UvDefault = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (-not $Uv -and (Test-Path $UvDefault)) { $Uv = $UvDefault }
    if (-not $Uv) {
        throw "未找到 uv。请先安装（例如 winget install astral-sh.uv），再重新运行本脚本。"
    }
    Write-Host "==> 安装 ASR 回检环境到 $AsrDir" -ForegroundColor Cyan
    New-Item -ItemType Directory -Force $AsrDir | Out-Null
    $AsrPython = Join-Path $AsrDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $AsrPython)) {
        Invoke-Native "创建 ASR 虚拟环境" { & $Uv venv --python 3.11 (Join-Path $AsrDir ".venv") }
    }
    Invoke-Native "安装 PyTorch（CPU）" {
        & $Uv pip install --python $AsrPython torch torchaudio --index-url https://download.pytorch.org/whl/cpu
    }
    Invoke-Native "安装 FunASR" { & $Uv pip install --python $AsrPython funasr }

    Write-Host "==> 下载识别模型 Paraformer-zh（约 1 GB）" -ForegroundColor Cyan
    $env:MODELSCOPE_CACHE = Join-Path $AsrDir ".modelscope"  # 与服务运行时的位置一致
    Invoke-Native "下载识别模型" {
        & $AsrPython -c "from funasr import AutoModel; AutoModel(model='paraformer-zh', device='cpu', disable_update=True, disable_pbar=True)"
    }

    Set-EnvValue "ASR_ENABLED" "true"
    Set-EnvValue "ASR_DIR" ($AsrDir -replace '\\', '/')
    Write-Host "已在 backend\.env 中启用 ASR 回检（ASR_DIR=$AsrDir）" -ForegroundColor Green
} else {
    Write-Host "未安装 ASR 回检（生成后显示「未回检」）。需要时运行 .\scripts\install.ps1 -WithAsr" -ForegroundColor DarkGray
}

Write-Host "安装完成。运行 .\scripts\start.ps1 启动服务。" -ForegroundColor Green
