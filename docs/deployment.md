# 部署说明

系统分为**服务端**（API 服务 + 本地推理引擎，需要 NVIDIA GPU）和 **Web 客户端**（由服务端托管的网页）。客户端设备只需要浏览器，不需要安装任何东西。

下文以当前服务端环境 **Windows 11** 为例；Linux 主机步骤相同，脚本换成对应 shell 即可。

## 1. 前置条件

| 组件 | 要求 |
| --- | --- |
| 系统 | Windows 11 |
| 显卡 | NVIDIA RTX 4070 SUPER（12 GB），驱动支持 CUDA 12.x |
| Python | 3.12（64 位） |
| Node.js | 20 及以上（仅构建前端时需要） |
| FFmpeg | 已加入 PATH |
| Git | 已安装 |

## 2. 目录与路径

- 正式部署放在**纯英文、无空格**路径，例如 `D:\apps\dubdesk`。
- 当前服务端主机的用户目录含中文，部分 Python/CUDA/模型工具在非 ASCII 路径下会出错，因此在 `.env` 中把缓存目录指向项目内：

```
HF_HOME=D:/apps/dubdesk/storage/models/hf
MODELSCOPE_CACHE=D:/apps/dubdesk/storage/models/modelscope
TORCH_HOME=D:/apps/dubdesk/storage/models/torch
```

## 3. 安装

```powershell
git clone https://github.com/<owner>/dubdesk.git D:\apps\dubdesk
cd D:\apps\dubdesk
.\scripts\install.ps1
```

脚本会：创建 `backend\.venv`、安装依赖、复制 `.env.example` 为 `.env` 并随机生成访问口令（安装结束时打印出来）、构建前端（若有 Node）。

可选：加 `-WithAsr` 同时安装自动质检用的 ASR 回检环境（FunASR，CPU 版，约 2 GB，需要 uv），见 [engines/funasr.md](engines/funasr.md)。

Linux 主机用 `./scripts/install.sh`（ASR 回检加 `--with-asr`），启动用 `./scripts/start.sh`。

口令保存在 `backend\.env` 的 `APP_ACCESS_TOKEN`，可改成自己的。其他配置项见 `.env.example` 中的说明。

常用选项（访问口令、云端 LLM、默认引擎、ASR 回检、自动重试、空闲卸载、自动备份）也可以在网页「设置」里修改：保存在数据库中，立即生效，并优先于 `.env`。

PyTorch（CUDA 版）与具体模型依赖在阶段 0 选定模型后，按 `docs/model-evaluation.md` 安装。

## 4. 启动

```powershell
.\scripts\start.ps1
```

默认监听 `0.0.0.0:8000`。客户端设备浏览器访问 `http://<Windows 局域网 IP>:8000`。

## 5. 局域网访问（Windows）

1. **固定 IP**：在路由器 DHCP 中为服务端主机做地址保留。
2. **防火墙**（管理员 PowerShell）：

```powershell
New-NetFirewallRule -DisplayName "DubDesk" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
```

3. 确认网络类型为「专用网络」。
4. **禁止睡眠**：设置 → 系统 → 电源 → 接通电源时「从不」睡眠。

## 6. 开机自启

**Windows**：用脚本注册「任务计划程序」任务，当前用户登录后在后台启动服务（没有窗口），异常退出后每分钟自动重启一次，最多 5 次。不需要管理员权限。

```powershell
.\scripts\autostart.ps1 -Install            # 注册；-Port 8000 可改端口
.\scripts\autostart.ps1 -Status             # 查看状态与上次运行结果
.\scripts\autostart.ps1 -Uninstall          # 取消（同时停止正在运行的服务）
.\scripts\autostart.ps1 -Install -DryRun    # 只显示将要注册的内容
```

日志在 `storage\logs\server.log`。登录后才会启动；如需开机后不登录也运行，可改用 NSSM 把 `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000` 注册为 Windows 服务（工作目录 `backend`）。

**Linux**：注册 systemd 用户服务，不需要 sudo：

```bash
./scripts/autostart.sh install              # 注册并立即启动；--port 8000 可改端口
./scripts/autostart.sh status
./scripts/autostart.sh uninstall
sudo loginctl enable-linger $USER           # 可选：开机即启动，不必登录
```

日志：`journalctl --user -u dubdesk -f`。

## 7. 更新

```powershell
git pull
.\scripts\install.ps1
```

然后重启服务。

只改了代码（没有新的 Python 依赖）时，`git pull` 后直接重启服务即可：启动脚本发现前端代码比 `frontend\dist` 新，会自动重新构建网页（需要装有 Node.js；构建失败时继续用旧版网页启动并给出提示）。不想自动构建时加 `-NoBuild`（Linux：`--no-build`）。

## 8. 备份与恢复

**自动备份**：服务每 24 小时备份一次数据库和音色参考录音，保存在 `storage\backups`，自动备份只保留最近 7 份（手动备份不会被自动删除）。数据库用 SQLite 在线备份，服务运行中也能得到完整快照。

```
BACKUP_INTERVAL_HOURS=24     # 0 关闭自动备份
BACKUP_KEEP=7
BACKUP_INCLUDE_AUDIO=false   # 生成的音频可重新生成，默认不备份
BACKUP_DIR=E:/backups/dubdesk   # 可选：放到另一块硬盘
```

**手动备份**：网页「系统」页点「立即备份」，可勾选是否包含生成的音频，也可在那里下载备份文件。建议定期把备份复制到另一块硬盘或另一台电脑。

备份**不包含** `backend\.env`；但在网页「设置」里改过的访问口令、云端 LLM 的 API 密钥和 AI 接入令牌保存在数据库里，**会随备份一起保存**。请像保管密码一样保管备份文件；备份外泄后，到「设置」里改口令、换密钥、重新生成 AI 接入令牌。

**恢复**（必须先停止服务）：

```powershell
backend\.venv\Scripts\python.exe scripts\restore.py --list                       # 列出备份
backend\.venv\Scripts\python.exe scripts\restore.py auto-20261205-030000.zip     # 按文件名恢复
backend\.venv\Scripts\python.exe scripts\restore.py E:\备份\manual-xxx.zip        # 或给出路径
```

Linux 把 `backend\.venv\Scripts\python.exe` 换成 `backend/.venv/bin/python`。恢复前会自动把当前数据备份为 `pre-restore-*.zip`，恢复错了可以用它再恢复回去。

## 9. 运行状态

网页「系统」页显示显卡显存、磁盘空间、模型是否已加载、生成队列、备份情况和最近的警告与错误；顶栏在有提醒时显示提醒数（磁盘不足、显存将满、默认引擎不可用、备份过期等）。

模型空闲 30 分钟（`ENGINE_IDLE_UNLOAD_MINUTES`，0 表示不卸载）后自动卸载、释放显存，下次生成时自动重新加载（IndexTTS 需要 1–4 分钟）。ASR 回检进程同样按此释放内存。
