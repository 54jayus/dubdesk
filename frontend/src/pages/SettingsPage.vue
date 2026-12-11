<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorMessage, type GeneralPatch, type GeneralSettings, type McpSettings } from '../api/client'
import { usePolling } from '../composables'
import { confirmDialog, copyText, toast } from '../ui'

const route = useRoute()
const router = useRouter()

const TABS = [
  { id: 'ai', label: 'AI 接入' },
  { id: 'llm', label: '云端 LLM' },
  { id: 'qc', label: '生成与质检' },
  { id: 'backup', label: '备份' },
  { id: 'security', label: '访问口令' },
] as const
type Tab = (typeof TABS)[number]['id']
const tab = computed<Tab>(() => (TABS.some((t) => t.id === route.query.tab) ? (route.query.tab as Tab) : 'ai'))
const setTab = (id: Tab) => router.replace({ query: { tab: id } })

const mcp = ref<McpSettings | null>(null)
const general = ref<GeneralSettings | null>(null)
const loadError = ref('')

async function load() {
  try {
    ;[mcp.value, general.value] = await Promise.all([api.settings.mcp(), api.settings.general()])
    resetLlmForm()
  } catch (e) {
    loadError.value = errorMessage(e)
  }
}

// ---- 标签下划线滑动 ----
const tabsEl = ref<HTMLElement | null>(null)
const line = ref({ x: 0, w: 0 })
const tabsOverflow = ref(false)
async function moveLine() {
  await nextTick()
  const el = tabsEl.value
  if (!el) return
  tabsOverflow.value = el.scrollWidth - el.clientWidth > 2
  const b = el.querySelector<HTMLElement>('button.on')
  if (b) line.value = { x: b.offsetLeft, w: b.offsetWidth }
}
watch(tab, moveLine)

// ---- AI 接入 ----
const CLIENT_HINTS: Record<string, string> = {
  'claude-code': '在终端运行这条命令即可，之后在 Claude Code 里输入 /mcp 可以看到 dubdesk。',
  codex: '追加到 ~/.codex/config.toml（Windows 为 %USERPROFILE%\\.codex\\config.toml）。',
  opencode: '合并到项目根目录的 opencode.json，或全局的 ~/.config/opencode/opencode.json。',
  generic: '在客户端的 MCP 设置里选「Streamable HTTP」，填地址和请求头；或直接导入这段 JSON。',
}
const client = ref('claude-code')
const snippet = computed(() => mcp.value?.snippets.find((s) => s.client === client.value) ?? null)
const showToken = ref(false)
const maskedToken = computed(() => (mcp.value ? mcp.value.token.slice(0, 6) + '•'.repeat(18) + mcp.value.token.slice(-4) : ''))
const busy = ref(false)

async function setMcp(enabled: boolean) {
  busy.value = true
  try {
    mcp.value = await api.settings.setMcp(enabled)
    toast(enabled ? 'AI 接入已开启' : 'AI 接入已关闭，已连接的客户端将无法再调用')
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    busy.value = false
  }
}

async function regenerate() {
  const ok = await confirmDialog({
    title: '重新生成令牌？',
    message: '旧令牌立即失效，已经配置好的 AI 客户端需要换成新的配置。',
    confirmText: '重新生成',
    danger: true,
  })
  if (!ok) return
  try {
    mcp.value = await api.settings.regenerateMcpToken()
    showToken.value = true
    toast('已生成新令牌，请重新复制配置')
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

const fmtTime = (t: string) => new Date(t).toLocaleTimeString('zh-CN', { hour12: false })
async function refreshCalls() {
  if (tab.value !== 'ai') return
  try {
    mcp.value = await api.settings.mcp()
  } catch {
    /* 下次再试 */
  }
}
const callsPoll = usePolling(refreshCalls, 5000, { pauseWhenHidden: true })

// ---- 通用设置：开关和下拉框改了就保存 ----
async function save(body: GeneralPatch, message = '已保存') {
  try {
    general.value = await api.settings.setGeneral(body)
    toast(message)
    return true
  } catch (e) {
    toast(errorMessage(e), 'error')
    return false
  }
}
async function saveNumber(key: keyof GeneralPatch, e: Event) {
  const input = e.target as HTMLInputElement
  const fallback = general.value ? (general.value as Record<string, unknown>)[key] : ''
  if (!input.checkValidity()) {
    toast(`请输入 ${input.min}–${input.max} 之间的数`, 'error')
    input.value = String(fallback ?? '')
    return
  }
  const ok = await save({ [key]: Number(input.value) } as GeneralPatch)
  if (!ok) input.value = String(fallback ?? '')
}

// ---- 云端 LLM ----
const llm = reactive({ provider: 'custom', base_url: '', api_key: '', clearKey: false, model: '', timeout: 120, chunk: 3000 })
const models = ref<string[]>([])
const probing = ref<'' | 'models' | 'test' | 'save'>('')
const probe = ref<{ ok: boolean; message: string } | null>(null)
const provider = computed(() => general.value?.providers.find((p) => p.id === llm.provider) ?? null)
const llmDirty = computed(() => {
  const g = general.value
  if (!g) return false
  return llm.provider !== g.llm_provider || llm.base_url !== g.llm_base_url || llm.model !== g.llm_model || !!llm.api_key || llm.clearKey
    || llm.timeout !== g.llm_timeout || llm.chunk !== g.llm_chunk_chars
})
const isLocal = computed(() => /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:|\/|$)/.test(llm.base_url))

function resetLlmForm() {
  const g = general.value
  if (!g) return
  Object.assign(llm, { provider: g.llm_provider, base_url: g.llm_base_url, api_key: '', clearKey: false, model: g.llm_model, timeout: g.llm_timeout, chunk: g.llm_chunk_chars })
  probe.value = null
}

function pickProvider() {
  const p = provider.value
  if (p && p.base_url) llm.base_url = p.base_url
  models.value = []
  probe.value = null
}

const keyArg = () => (llm.clearKey ? '' : llm.api_key || null)

async function fetchModels() {
  probing.value = 'models'
  probe.value = null
  try {
    const r = await api.settings.llmModels(llm.base_url, keyArg())
    probe.value = r
    models.value = r.models ?? []
    if (r.ok && !llm.model && models.value.length) llm.model = models.value[0]
  } catch (e) {
    probe.value = { ok: false, message: errorMessage(e) }
  } finally {
    probing.value = ''
  }
}

async function testLlm() {
  probing.value = 'test'
  probe.value = null
  try {
    probe.value = await api.settings.llmTest(llm.base_url, keyArg(), llm.model)
  } catch (e) {
    probe.value = { ok: false, message: errorMessage(e) }
  } finally {
    probing.value = ''
  }
}

async function saveLlm() {
  probing.value = 'save'
  const body: GeneralPatch = { llm_provider: llm.provider, llm_base_url: llm.base_url, llm_model: llm.model, llm_timeout: llm.timeout, llm_chunk_chars: llm.chunk }
  if (llm.clearKey) body.llm_api_key = ''
  else if (llm.api_key) body.llm_api_key = llm.api_key
  if (await save(body, 'LLM 设置已保存')) resetLlmForm()
  probing.value = ''
}

// ---- 访问口令 ----
const pw = reactive({ current: '', next: '', again: '' })
const pwBusy = ref(false)
const pwError = computed(() => {
  if (!pw.next) return ''
  if (pw.next.trim().length < 6) return '新口令至少 6 位'
  if (pw.again && pw.again !== pw.next) return '两次输入不一致'
  return ''
})
const canChangePw = computed(() => {
  if (pwBusy.value || !pw.next || pw.next !== pw.again || !!pwError.value) return false
  if (general.value?.access_token_set && !pw.current) return false
  return true
})
async function changePassword() {
  if (!canChangePw.value) return
  pwBusy.value = true
  try {
    await api.settings.changeAccessToken(pw.current, pw.next)
    Object.assign(pw, { current: '', next: '', again: '' })
    toast('访问口令已修改，其他设备需要用新口令重新登录')
    general.value = await api.settings.general()
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    pwBusy.value = false
  }
}

onMounted(async () => {
  window.addEventListener('resize', moveLine)
  await load()
  await moveLine()
  callsPoll.start()
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', moveLine)
})
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div>
        <h1>设置</h1>
        <p class="lead">修改即时生效，保存在本机数据库里，优先于 <code>backend/.env</code>。</p>
      </div>
    </header>

    <div class="tabs-wrap" :class="{ overflow: tabsOverflow }">
      <div ref="tabsEl" class="tabs" role="tablist">
        <button v-for="t in TABS" :key="t.id" role="tab" :aria-selected="tab === t.id" :class="{ on: tab === t.id }" @click="setTab(t.id)">{{ t.label }}</button>
        <span class="line" :style="{ transform: `translateX(${line.x}px)`, width: line.w + 'px' }" />
      </div>
    </div>

    <div v-if="loadError" class="error">{{ loadError }}</div>
    <div v-else-if="!mcp || !general" class="stack" style="margin-top: 24px">
      <div class="skeleton" style="height: 120px" /><div class="skeleton" style="height: 220px" />
    </div>

    <!-- AI 接入 -->
    <section v-else-if="tab === 'ai'" class="panel">
      <div class="intro">
        <h2>在 AI 对话里直接处理文稿</h2>
        <p class="muted">
          把 DubDesk 接到你正在用的 AI 客户端（Claude Code、Codex、opencode、Cherry Studio……）。之后在对话里说
          「用 DubDesk 处理文稿《第 3 集》」，AI 会按配音规则分段、标语气和停顿、提示读音，写回后这里立刻能看到，不满意可一键撤销。
          用的是你客户端里现成的模型，不需要另配 API 密钥。
        </p>
      </div>

      <div class="card block">
        <div class="setting">
          <div>
            <h3>允许 AI 客户端接入</h3>
            <p class="muted small">关闭后所有客户端都无法调用；令牌保持不变。</p>
          </div>
          <label class="switch"><input type="checkbox" :checked="mcp.enabled" :disabled="busy" aria-label="允许 AI 客户端接入" @change="setMcp(($event.target as HTMLInputElement).checked)" /><span /></label>
        </div>
        <hr />
        <div class="setting">
          <div class="grow">
            <h3>服务地址</h3>
            <div class="row"><code class="value">{{ mcp.url }}</code><button class="btn small ghost" @click="copyText(mcp.url, '地址已复制')">复制</button></div>
            <p class="muted small">AI 客户端和本服务不在同一台电脑时，把 127.0.0.1 换成本机的局域网地址。</p>
          </div>
        </div>
        <hr />
        <div class="setting">
          <div class="grow">
            <h3>令牌</h3>
            <div class="row">
              <code class="value">{{ showToken ? mcp.token : maskedToken }}</code>
              <button class="btn small ghost" @click="showToken = !showToken">{{ showToken ? '隐藏' : '显示' }}</button>
              <button class="btn small ghost" @click="copyText(mcp.token, '令牌已复制')">复制</button>
              <button class="btn small ghost danger" @click="regenerate">重新生成</button>
            </div>
            <p class="muted small">独立于网页访问口令，只能调用下面列出的工具。泄露后点「重新生成」即可作废。</p>
          </div>
        </div>
      </div>

      <div class="card block" :class="{ dim: !mcp.enabled }">
        <h3>配置客户端</h3>
        <div class="seg-ctl" role="tablist" aria-label="AI 客户端类型">
          <button v-for="s in mcp.snippets" :key="s.client" role="tab" :aria-selected="client === s.client" :class="{ on: client === s.client }" @click="client = s.client">{{ s.label }}</button>
        </div>
        <p class="muted small">{{ CLIENT_HINTS[client] }}</p>
        <div v-if="snippet" class="code">
          <pre>{{ showToken ? snippet.text : snippet.text.replaceAll(mcp.token, maskedToken) }}</pre>
          <button class="btn small" @click="copyText(snippet.text, '配置已复制（含令牌）')">复制</button>
        </div>
      </div>

      <div class="grid2">
        <div class="card block">
          <h3>提供给 AI 的工具 <span class="faint">{{ mcp.tools.length }}</span></h3>
          <ul class="tools">
            <li v-for="t in mcp.tools" :key="t.name">
              <span class="mono small">{{ t.name }}</span>
              <span class="muted small">{{ t.title !== t.name ? t.title : t.description }}</span>
              <span class="badge plain" :class="t.read_only ? '' : 'warning'">{{ t.read_only ? '只读' : '会修改' }}</span>
            </li>
          </ul>
        </div>
        <div class="card block">
          <h3>最近调用</h3>
          <div v-if="!mcp.recent_calls.length" class="empty small">还没有调用。配置好客户端后，在对话里让 AI「列出 DubDesk 的文稿」试试。</div>
          <ul v-else class="calls">
            <li v-for="(c, i) in mcp.recent_calls" :key="i">
              <span class="faint mono small">{{ fmtTime(c.time) }}</span>
              <span class="mono small">{{ c.tool }}</span>
              <span class="small msg" :class="c.ok ? 'muted' : 'bad'" :title="c.message">{{ c.message }}</span>
            </li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 云端 LLM -->
    <section v-else-if="tab === 'llm'" class="panel">
      <div class="intro">
        <h2>网页里的「智能预处理」</h2>
        <p class="muted">
          推荐优先用「AI 接入」：在对话里处理，可以随时追问和调整。这里配置的是网页上一键预处理用的模型（OpenAI 兼容接口），
          没配置时自动用规则分段。原文会发送给所选服务商。
        </p>
      </div>

      <div class="card block">
        <div class="setting">
          <div>
            <h3>使用云端 LLM</h3>
            <p class="muted small">
              <template v-if="general.llm_configured">已配置：{{ general.llm_model }}</template>
              <template v-else>尚未配置完成，预处理会使用规则。</template>
            </p>
          </div>
          <label class="switch"><input type="checkbox" :checked="general.llm_enabled" aria-label="使用云端 LLM" @change="save({ llm_enabled: ($event.target as HTMLInputElement).checked })" /><span /></label>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>发送前隐藏敏感信息</h3>
            <p class="muted small">手机号、邮箱、身份证号等替换成占位符再发送，返回后还原。</p>
          </div>
          <label class="switch"><input type="checkbox" :checked="general.llm_mask_sensitive" aria-label="发送前隐藏敏感信息" @change="save({ llm_mask_sensitive: ($event.target as HTMLInputElement).checked })" /><span /></label>
        </div>
      </div>

      <form class="card block form" @submit.prevent="saveLlm">
        <h3>模型服务</h3>
        <label class="field">服务商
          <select v-model="llm.provider" @change="pickProvider">
            <option v-for="p in general.providers" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </label>
        <label class="field">接口地址（Base URL）
          <input v-model.trim="llm.base_url" placeholder="https://…/v1" required />
          <span v-if="provider?.doc" class="small"><a :href="provider.doc" target="_blank" rel="noopener">在哪里获取密钥 ↗</a></span>
        </label>
        <label class="field">API 密钥
          <input v-model.trim="llm.api_key" type="password" autocomplete="off" :disabled="llm.clearKey"
            :placeholder="general.llm_api_key_set ? `已保存（${general.llm_api_key_hint}），留空则不修改` : isLocal ? '本机服务可以不填' : 'sk-…'" />
          <label v-if="general.llm_api_key_set" class="check small"><input v-model="llm.clearKey" type="checkbox" /> 清除已保存的密钥</label>
        </label>
        <label class="field">模型
          <div class="row">
            <input v-model.trim="llm.model" list="llm-models" placeholder="例如 deepseek-chat" style="flex: 1" />
            <button type="button" class="btn" :disabled="!llm.base_url || !!probing" @click="fetchModels">{{ probing === 'models' ? '获取中…' : '获取模型列表' }}</button>
          </div>
          <datalist id="llm-models"><option v-for="m in models" :key="m" :value="m" /></datalist>
        </label>
        <details class="adv">
          <summary class="small muted">高级</summary>
          <div class="row" style="gap: 16px; margin-top: 10px">
            <label class="field">超时（秒）<input v-model.number="llm.timeout" type="number" min="5" max="600" style="width: 120px" /></label>
            <label class="field">每次发送字数<input v-model.number="llm.chunk" type="number" min="200" max="20000" step="100" style="width: 140px" /></label>
          </div>
        </details>
        <div v-if="probe" class="notice" :class="probe.ok ? 'info' : 'error'">{{ probe.message }}</div>
        <div class="row actions">
          <button type="button" class="btn" :disabled="!llm.base_url || !llm.model || !!probing" @click="testLlm">{{ probing === 'test' ? '测试中…' : '测试连接' }}</button>
          <div class="spacer" />
          <button v-if="llmDirty" type="button" class="btn ghost" @click="resetLlmForm">放弃修改</button>
          <button class="btn primary" :disabled="!llmDirty || !!probing">保存</button>
        </div>
      </form>
    </section>

    <!-- 生成与质检 -->
    <section v-else-if="tab === 'qc'" class="panel">
      <div class="card block">
        <div class="setting">
          <div>
            <h3>默认合成引擎</h3>
            <p class="muted small">文稿没有单独指定引擎时使用。</p>
          </div>
          <select :value="general.default_engine" aria-label="默认合成引擎" @change="save({ default_engine: ($event.target as HTMLSelectElement).value })">
            <option v-for="e in general.engines" :key="String(e.id)" :value="String(e.id)">{{ e.name }}</option>
          </select>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>ASR 回检</h3>
            <p class="muted small">生成后用语音识别核对漏字、多字和读错的字，需要额外约 1 GB 显存。</p>
            <p v-if="!general.asr_installed" class="small warn-text">{{ general.asr_reason }}</p>
          </div>
          <label class="switch"><input type="checkbox" :checked="general.asr_enabled" :disabled="!general.asr_installed && !general.asr_enabled" aria-label="ASR 回检" @change="save({ asr_enabled: ($event.target as HTMLInputElement).checked })" /><span /></label>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>说话人相似度</h3>
            <p class="muted small">回检时比较合成音频和参考录音像不像同一个人，偏低的片段提醒试听（音色跑偏）。需要先开启 ASR 回检；第一次使用会下载约 28 MB 的模型；不足 1 秒的短句不比较。</p>
          </div>
          <label class="switch"><input type="checkbox" :checked="general.qc_speaker_check" :disabled="!general.asr_enabled" aria-label="说话人相似度" @change="save({ qc_speaker_check: ($event.target as HTMLInputElement).checked })" /><span /></label>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>回检不通过时自动重试</h3>
            <p class="muted small">换随机种子重新生成，通过即停，保留最好的一版。字母读两遍这类偶发错误通常一两次就好。</p>
          </div>
          <div class="row">
            <template v-if="general.qc_auto_retry">
              <span class="muted small">最多</span>
              <input type="number" min="1" max="5" :value="general.qc_max_retries" style="width: 64px" aria-label="最多重试次数" @change="saveNumber('qc_max_retries', $event)" />
              <span class="muted small">次</span>
            </template>
            <label class="switch"><input type="checkbox" :checked="general.qc_auto_retry" aria-label="自动重试" @change="save({ qc_auto_retry: ($event.target as HTMLInputElement).checked })" /><span /></label>
          </div>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>空闲多久后卸载模型</h3>
            <p class="muted small">释放显存给其他程序；下次生成时重新加载（1–4 分钟）。0 表示不卸载。</p>
          </div>
          <div class="row"><input type="number" min="0" max="1440" :value="general.engine_idle_unload_minutes" style="width: 90px" aria-label="空闲卸载分钟数" @change="saveNumber('engine_idle_unload_minutes', $event)" /><span class="muted">分钟</span></div>
        </div>
      </div>
    </section>

    <!-- 备份 -->
    <section v-else-if="tab === 'backup'" class="panel">
      <div class="card block">
        <div class="setting">
          <div>
            <h3>自动备份间隔</h3>
            <p class="muted small">0 表示不自动备份。手动备份和恢复在「系统」页。</p>
          </div>
          <div class="row"><input type="number" min="0" max="720" :value="general.backup_interval_hours" style="width: 90px" aria-label="自动备份间隔小时" @change="saveNumber('backup_interval_hours', $event)" /><span class="muted">小时</span></div>
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>保留份数</h3>
            <p class="muted small">超过后删除最早的自动备份，手动备份不受影响。</p>
          </div>
          <input type="number" min="1" max="100" :value="general.backup_keep" style="width: 90px" aria-label="备份保留份数" @change="saveNumber('backup_keep', $event)" />
        </div>
        <hr />
        <div class="setting">
          <div>
            <h3>自动备份包含生成的音频</h3>
            <p class="muted small">音频可以重新生成，通常不必备份；包含后备份会大很多。</p>
          </div>
          <label class="switch"><input type="checkbox" :checked="general.backup_include_audio" aria-label="自动备份包含生成的音频" @change="save({ backup_include_audio: ($event.target as HTMLInputElement).checked })" /><span /></label>
        </div>
      </div>
    </section>

    <!-- 访问口令 -->
    <section v-else-if="tab === 'security'" class="panel">
      <form class="card block form narrow" @submit.prevent="changePassword">
        <h3>修改网页访问口令</h3>
        <p class="muted small">修改后，当前浏览器会自动保持登录，其他设备需要用新口令重新登录。AI 接入的令牌不受影响。</p>
        <label v-if="general.access_token_set" class="field">当前口令<input v-model="pw.current" type="password" autocomplete="current-password" required /></label>
        <label class="field">新口令<input v-model="pw.next" type="password" autocomplete="new-password" minlength="6" required /></label>
        <label class="field">再输入一次<input v-model="pw.again" type="password" autocomplete="new-password" required /></label>
        <div v-if="pwError" class="small warn-text">{{ pwError }}</div>
        <div class="row actions"><div class="spacer" /><button class="btn primary" :disabled="!canChangePw">{{ pwBusy ? '修改中…' : '修改口令' }}</button></div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.tabs-wrap { position: relative; margin: 28px 0; }
.tabs { position: relative; display: flex; gap: 28px; box-shadow: inset 0 -1px 0 var(--border); overflow-x: auto; overflow-y: hidden; scrollbar-width: none; }
.tabs button { border: none; background: none; padding: 10px 0 12px; cursor: pointer; color: var(--muted); font-size: 14.5px; white-space: nowrap; }
.tabs button:hover, .tabs button.on { color: var(--text); }
.tabs .line { position: absolute; left: 0; bottom: 0; height: 2px; background: var(--text); transition: transform 0.36s var(--ease-glide), width 0.36s var(--ease-glide); }
.panel { display: flex; flex-direction: column; gap: 20px; animation: rise 0.32s var(--ease-out); }
@keyframes rise { from { opacity: 0; transform: translateY(6px); } }
.intro p { margin: 6px 0 0; max-width: 720px; }
.block { padding: 20px 24px; display: flex; flex-direction: column; gap: 14px; }
.block.dim { opacity: 0.55; }
.setting { display: flex; align-items: center; gap: 24px; }
.setting > div:first-child { flex: 1; }
.setting p { margin: 2px 0 0; }
.grow { flex: 1; min-width: 0; }
.value { font-size: 13px; padding: 4px 8px; word-break: break-all; }
.seg-ctl { display: inline-flex; flex-wrap: wrap; gap: 2px; padding: 3px; background: var(--surface-2); border-radius: 999px; align-self: flex-start; }
.seg-ctl button { border: none; background: none; padding: 4px 14px; border-radius: 999px; cursor: pointer; color: var(--muted); font-size: 13px; transition: background 0.2s, color 0.2s; }
.seg-ctl button.on { background: var(--surface); color: var(--text); box-shadow: var(--shadow), 0 0 0 1px var(--border); }
.code { position: relative; background: var(--surface-2); border-radius: var(--radius-s); }
.code pre { margin: 0; padding: 14px 16px; font-family: var(--font-mono); font-size: 12.5px; line-height: 1.6; overflow-x: auto; white-space: pre-wrap; word-break: break-all; padding-right: 80px; }
.code .btn { position: absolute; top: 10px; right: 10px; }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 20px; }
.tools, .calls { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.tools li { display: grid; grid-template-columns: 140px 1fr auto; gap: 10px; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--border); }
.tools li:last-child, .calls li:last-child { border-bottom: none; }
.calls { max-height: 340px; overflow-y: auto; }
.calls li { display: grid; grid-template-columns: 70px 130px 1fr; gap: 10px; padding: 6px 0; border-bottom: 1px solid var(--border); align-items: baseline; }
.msg { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bad { color: var(--danger); }
.empty { padding: 24px 8px; }
.form { gap: 16px; }
.form.narrow { max-width: 520px; }
.actions { margin-top: 4px; }
.adv summary { cursor: pointer; }
.warn-text { color: var(--warn); margin: 4px 0 0; }
.tabs-wrap.overflow::after {
  content: ''; position: absolute; top: 0; right: 0; bottom: 1px; width: 28px; pointer-events: none;
  background: linear-gradient(to right, transparent, var(--bg));
}
@media (max-width: 760px) {
  .tabs { gap: 18px; padding-right: 28px; }
  .block { padding: 16px; }
  .setting { flex-direction: column; align-items: flex-start; gap: 10px; }
  .tools li { grid-template-columns: 1fr auto; }
  .tools li .muted { grid-column: 1 / -1; }
  .calls li { grid-template-columns: 60px 1fr; }
  .calls li .msg { grid-column: 1 / -1; }
}
</style>
