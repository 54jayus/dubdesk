# 开机自启（Windows）：用「任务计划程序」在当前用户登录时启动服务端，崩溃后自动重启
# 用法：
#   .\scripts\autostart.ps1 -Install [-Port 8000]   注册（不需要管理员权限）
#   .\scripts\autostart.ps1 -Uninstall              取消
#   .\scripts\autostart.ps1 -Status                 查看
#   .\scripts\autostart.ps1 -Install -DryRun        只显示将要注册的内容
# 服务在后台运行，没有窗口；日志见 storage\logs\server.log。
param(
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Status,
    [switch]$DryRun,
    [int]$Port = 8000,
    [string]$TaskName = "DubDesk"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$StartScript = Join-Path $Root "scripts\start.ps1"

if (-not ($Install -or $Uninstall -or $Status)) {
    Get-Content $PSCommandPath -TotalCount 7 | Select-Object -Skip 1 | ForEach-Object { $_ -replace '^# ?', '' }
    exit 0
}

if ($Status) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) { Write-Host "未注册开机自启。"; exit 0 }
    $info = $task | Get-ScheduledTaskInfo
    Write-Host "任务：$TaskName（$($task.State)）"
    Write-Host "命令：$($task.Actions[0].Execute) $($task.Actions[0].Arguments)"
    Write-Host "上次运行：$($info.LastRunTime)  结果：$($info.LastTaskResult)"
    exit 0
}

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        if ($DryRun) { Write-Host "将删除任务：$TaskName"; exit 0 }
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "已取消开机自启（正在运行的服务也已停止）。" -ForegroundColor Green
    } else {
        Write-Host "未注册开机自启，无需取消。"
    }
    exit 0
}

if (-not (Test-Path (Join-Path $Root "backend\.venv"))) {
    throw "未找到 backend\.venv，请先运行 .\scripts\install.ps1"
}
$user = "$env:USERDOMAIN\$env:USERNAME"
$arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`" -Port $Port"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
# 不限运行时长；崩溃后每分钟重试，最多 5 次；用电池时也运行
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

if ($DryRun) {
    Write-Host "将注册任务：$TaskName"
    Write-Host "  触发：用户 $user 登录时"
    Write-Host "  命令：powershell.exe $arguments"
    Write-Host "  工作目录：$Root"
    Write-Host "  崩溃重启：每 1 分钟，最多 5 次；不限运行时长"
    exit 0
}

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "DubDesk 服务端（$Root）" -Force | Out-Null
Write-Host "已注册开机自启：用户 $user 登录后在后台启动服务（端口 $Port）。" -ForegroundColor Green
Write-Host "现在就启动：Start-ScheduledTask -TaskName '$TaskName'；查看：.\scripts\autostart.ps1 -Status"
Write-Host "提示：登录后才会启动。如需不登录也运行，见 docs\deployment.md 的 NSSM 方式。" -ForegroundColor DarkGray
