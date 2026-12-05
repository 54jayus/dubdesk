<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, errorMessage, type Backup, type SystemStatus } from '../api/client'
import { confirmDialog, toast } from '../ui'

const status = ref<SystemStatus | null>(null)
const backups = ref<Backup[]>([])
const error = ref('')
const creating = ref(false)
const includeAudio = ref(false)
let timer: number | undefined

const KIND_LABELS: Record<string, string> = { manual: '手动', auto: '自动', 'pre-restore': '恢复前' }

async function load() {
  try {
    ;[status.value, backups.value] = await Promise.all([api.system.status(), api.system.backups()])
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function createBackup() {
  creating.value = true
  error.value = ''
  try {
    await api.system.createBackup(includeAudio.value)
    toast('备份完成')
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    creating.value = false
  }
}

async function removeBackup(b: Backup) {
  if (!(await confirmDialog({ title: '删除这个备份？', message: `${b.name}\n删除后无法找回。`, confirmText: '删除', danger: true }))) return
  try {
    await api.system.deleteBackup(b.name)
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

const fmt = (t: string | null | undefined) => (t ? new Date(t).toLocaleString('zh-CN', { hour12: false }) : '—')
const pct = (a: number | null | undefined, b: number | null | undefined) => (a != null && b ? Math.round((a / b) * 100) : null)
const idle = (s: number | null | undefined) => (s == null ? '' : s < 60 ? '刚刚使用' : `空闲 ${Math.round(s / 60)} 分钟`)
const diskPct = computed(() => (status.value ? 100 - (pct(status.value.disk.free_gb, status.value.disk.total_gb) ?? 0) : 0))

onMounted(() => {
  load()
  timer = window.setInterval(load, 10_000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="page stack">
    <header class="page-head">
      <div>
        <h1>系统</h1>
        <p class="lead">显卡、模型、队列和备份的运行状态。自动备份等选项在 <router-link :to="{ name: 'settings', query: { tab: 'backup' } }">设置</router-link> 里修改。</p>
      </div>
    </header>
    <div v-if="error" class="error">{{ error }} <button class="btn small link" @click="error = ''">关闭</button></div>

    <template v-if="status">
      <div v-for="a in status.alerts" :key="a.message" :class="a.level === 'error' ? 'error' : 'warn'">{{ a.message }}</div>

      <div class="grid">
        <div class="card stat">
          <h2>显卡</h2>
          <template v-if="status.gpu?.length">
            <div v-for="g in status.gpu" :key="g.name" class="stack-s">
              <div>{{ g.name }}</div>
              <div class="meter"><div :style="{ width: (pct(g.memory_used_mb, g.memory_total_mb) ?? 0) + '%' }" /></div>
              <div class="muted small">
                显存 {{ ((g.memory_used_mb ?? 0) / 1024).toFixed(1) }} / {{ ((g.memory_total_mb ?? 0) / 1024).toFixed(1) }} GB
                <template v-if="g.utilization != null"> · 占用率 {{ g.utilization }}%</template>
                <template v-if="g.temperature != null"> · {{ g.temperature }}℃</template>
              </div>
            </div>
          </template>
          <div v-else class="muted">未检测到 NVIDIA 显卡（或未安装驱动）</div>
        </div>

        <div class="card stat">
          <h2>磁盘</h2>
          <div class="meter"><div :style="{ width: diskPct + '%' }" /></div>
          <div class="muted small">剩余 {{ status.disk.free_gb }} GB / 共 {{ status.disk.total_gb }} GB</div>
          <div class="muted small path">{{ status.disk.path }}</div>
        </div>

        <div class="card stat">
          <h2>模型</h2>
          <div v-for="e in status.engines" :key="e.id" class="row small">
            <span>{{ e.name }}<span v-if="e.is_default" class="muted">（默认）</span></span>
            <div class="spacer" />
            <span v-if="!e.available" class="badge failed" :title="e.reason">不可用</span>
            <span v-else-if="e.loaded" class="badge done">已加载 · {{ idle(e.idle_seconds) }}</span>
            <span v-else class="badge">未加载</span>
          </div>
          <div class="row small">
            <span>ASR 回检</span>
            <div class="spacer" />
            <span v-if="!status.asr.enabled" class="badge">未启用</span>
            <span v-else-if="!status.asr.available" class="badge failed" :title="status.asr.reason">不可用</span>
            <span v-else class="badge" :class="status.asr.loaded ? 'done' : ''">{{ status.asr.loaded ? '已加载' : '未加载' }}</span>
          </div>
          <div class="muted small">
            {{ status.idle_unload_minutes > 0 ? `空闲 ${status.idle_unload_minutes} 分钟后自动卸载，下次生成时重新加载` : '不自动卸载' }}
          </div>
        </div>

        <div class="card stat">
          <h2>生成队列</h2>
          <div>{{ status.worker_busy ? '正在生成' : '空闲' }}<span class="muted">，排队 {{ status.queue_size }} 个任务</span></div>
          <div class="muted small">ffmpeg {{ status.ffmpeg ? '可用' : '未找到' }} · 版本 {{ status.version }}</div>
        </div>
      </div>

      <div class="card stack">
        <div class="row">
          <h2>备份</h2>
          <span class="muted small">
            {{ status.backup.interval_hours > 0 ? `每 ${status.backup.interval_hours} 小时自动备份` : '未开启自动备份' }}
            · 上次 {{ fmt(status.backup.last_at) }}
          </span>
          <div class="spacer" />
          <label class="row small" title="生成的音频可以重新生成，通常不必备份；包含后备份会大很多">
            <input v-model="includeAudio" type="checkbox" /> 包含生成的音频
          </label>
          <button class="btn primary" :disabled="creating" @click="createBackup">{{ creating ? '备份中…' : '立即备份' }}</button>
        </div>
        <div class="muted small">
          备份包含数据库（文稿、片段、词典、音色信息，以及在「设置」里改过的口令、API 密钥和 AI 接入令牌）和音色参考录音，请妥善保管备份文件；不含 backend/.env。
          恢复需要先停止服务，再运行 <code>scripts/restore.py</code>（见部署文档「备份与恢复」）。
        </div>
        <table>
          <thead><tr><th>文件</th><th>类型</th><th>时间</th><th>大小</th><th>内容</th><th></th></tr></thead>
          <tbody>
            <tr v-for="b in backups" :key="b.name">
              <td><code>{{ b.name }}</code></td>
              <td>{{ KIND_LABELS[b.kind] ?? b.kind }}</td>
              <td>{{ fmt(b.created_at) }}</td>
              <td>{{ b.size_mb.toFixed(1) }} MB</td>
              <td class="muted">{{ b.include_audio ? '含音频' : '不含音频' }}</td>
              <td style="text-align: right; white-space: nowrap">
                <a class="btn small" :href="api.system.backupUrl(b.name)" download>下载</a>
                <button class="btn small danger" @click="removeBackup(b)">删除</button>
              </td>
            </tr>
            <tr v-if="!backups.length"><td colspan="6" class="muted">还没有备份</td></tr>
          </tbody>
        </table>
      </div>

      <div class="card stack">
        <h2>最近的警告与错误</h2>
        <div v-if="!status.recent_errors.length" class="muted small">服务启动以来没有警告或错误</div>
        <div v-for="(e, i) in status.recent_errors" :key="i" class="row small log">
          <span class="badge" :class="e.level === 'WARNING' ? 'warning' : 'failed'">{{ e.level === 'WARNING' ? '警告' : '错误' }}</span>
          <span class="muted">{{ fmt(e.time) }}</span>
          <span class="msg">{{ e.message }}</span>
        </div>
      </div>
    </template>
    <p v-else-if="!error" class="muted">加载中…</p>
  </div>
</template>

<style scoped>
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
.stat { padding: 16px 20px; display: flex; flex-direction: column; gap: 6px; }
.stack-s { display: flex; flex-direction: column; gap: 4px; }
.meter { height: 6px; border-radius: 3px; background: var(--surface-2); overflow: hidden; }
.meter > div { height: 100%; background: var(--ink); }
.path { word-break: break-all; }
.log { align-items: baseline; gap: 8px; }
.msg { flex: 1; word-break: break-all; }
code { background: var(--surface-2); padding: 0 4px; border-radius: 4px; }
</style>
