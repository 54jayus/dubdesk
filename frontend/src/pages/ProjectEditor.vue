<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import SegmentCard from '../components/SegmentCard.vue'
import { api, errorMessage, needsListening, STATUS_LABELS, type Engine, type ExportFormat, type Job, type Mode, type Project, type Subject, type Segment, type Voice } from '../api/client'
import { confirmDialog, toast } from '../ui'

const props = defineProps<{ id: number }>()

const project = ref<Project | null>(null)
const voices = ref<Voice[]>([])
const engines = ref<Engine[]>([])
const llmReady = ref(false)
const job = ref<Job | null>(null)
const error = ref('')
const notices = ref<string[]>([])
const originalText = ref('')
const useLlm = ref(true)
const showSource = ref(false)
const preprocessing = ref(false)
const restoring = ref(false)
const exporting = ref('')
let timer: number | undefined
let watchTimer: number | undefined

const jobActive = computed(() => !!job.value && ['queued', 'running'].includes(job.value.status))
const engine = computed(() => {
  const id = project.value?.engine_id
  return engines.value.find((e) => (id ? e.id === id : e.is_default)) ?? null
})
const voice = computed(() => voices.value.find((v) => v.id === project.value?.voice_id) ?? null)
const voiceProblem = computed(() => {
  if (!engine.value?.capabilities.requires_reference) return ''
  if (!voice.value) return '当前引擎需要音色，请先选择音色'
  if (!voice.value.references.length) return `音色「${voice.value.name}」还没有参考录音，请到「音色」页面上传`
  return ''
})
const segments = computed(() => project.value?.segments ?? [])
const onlySuspicious = ref(false)
const visibleSegments = computed(() => (onlySuspicious.value ? segments.value.filter(needsListening) : segments.value))
const qcSummary = computed(() => {
  const count = (state: string) => segments.value.filter((s) => s.qc_state === state).length
  const parts = [
    ['质检通过', count('pass')], ['重试后通过', count('retried')], ['待确认', count('review')],
    ['已确认', count('confirmed')], ['未回检', count('unchecked')],
  ].filter(([, n]) => n)
  return parts.length ? parts.map(([label, n]) => `${n} 段${label}`).join('，') : ''
})
const listenCount = computed(() => segments.value.filter(needsListening).length)
const etaText = computed(() => {
  const s = job.value?.eta_seconds
  if (s == null) return ''
  return s < 60 ? `预计还需不到 1 分钟` : `预计还需约 ${Math.round(s / 60)} 分钟`
})
const doneCount = computed(() => segments.value.filter((s) => s.current_audio_id).length)
const progress = computed(() => (job.value && job.value.total ? Math.round(((job.value.done + job.value.failed) / job.value.total) * 100) : 0))

// ---- 撤销整体替换 ----
const SOURCE_LABELS: Record<string, string> = { ai: 'AI 助手', web: '网页预处理', restore: '撤销操作' }
const lastSnapshot = computed(() => project.value?.snapshots?.at(-1) ?? null)
const dismissedSnapshot = ref('')
const undoVisible = computed(() => !!lastSnapshot.value && dismissedSnapshot.value !== lastSnapshot.value.created_at)
const ago = (t: string) => {
  const m = Math.round((Date.now() - new Date(t).getTime()) / 60000)
  return m < 1 ? '刚刚' : m < 60 ? `${m} 分钟前` : m < 1440 ? `${Math.round(m / 60)} 小时前` : new Date(t).toLocaleDateString('zh-CN')
}

async function restore() {
  if (!project.value || !lastSnapshot.value) return
  const ok = await confirmDialog({
    title: '恢复上一版分段？',
    message: `恢复为 ${ago(lastSnapshot.value.created_at)}替换前的 ${lastSnapshot.value.segment_count} 段。当前分段会另存一份，可以再撤销回来；已生成的音频会被清除。`,
    confirmText: '恢复',
  })
  if (!ok) return
  restoring.value = true
  try {
    setProject(await api.projects.restoreSegments(props.id))
    toast('已恢复上一版分段')
  } catch (e) {
    fail(e)
  } finally {
    restoring.value = false
  }
}

function fail(e: unknown) {
  error.value = errorMessage(e)
}

// ---- 外部修改（AI 通过 MCP 改了文稿）时自动刷新 ----
function signature(p: Project) {
  return JSON.stringify([
    p.title, p.voice_id, p.mode, p.subject, p.snapshots?.length ?? 0,
    p.segments.map((s) => [s.id, s.source_text, s.text, s.style, s.speed, s.pause_after_ms, s.pronunciations, s.current_audio_id, s.qc_state]),
  ])
}
let lastSig = ''
function setProject(p: Project) {
  project.value = p
  lastSig = signature(p)
}

async function watchExternal() {
  if (!project.value || document.hidden || jobActive.value || preprocessing.value || restoring.value) return
  // 正在编辑某个输入框时不打断
  const el = document.activeElement
  if (el && ['TEXTAREA', 'INPUT', 'SELECT'].includes(el.tagName) && el.closest('.editor')) return
  try {
    const p = await api.projects.get(props.id)
    const sig = signature(p)
    if (sig === lastSig) return
    const replaced = (p.snapshots?.length ?? 0) !== (project.value.snapshots?.length ?? 0)
      || p.segments.length !== project.value.segments.length
    setProject(p)
    if (!p.segments.length || !showSource.value) originalText.value = p.original_text
    if (replaced) {
      dismissedSnapshot.value = ''
      showSource.value = false
    }
    toast(replaced ? '分段已在别处整体更新（例如 AI 助手）' : '文稿已在别处更新，已刷新', 'info',
      { ms: 6000, action: replaced ? { label: '撤销', run: restore } : undefined })
  } catch {
    /* 下次再试 */
  }
}

async function load() {
  try {
    const [p, v, e, jobs, h] = await Promise.all([api.projects.get(props.id), api.voices.list(), api.engines(), api.projects.jobs(props.id), api.health()])
    setProject(p)
    voices.value = v
    engines.value = e
    llmReady.value = h.llm_configured
    useLlm.value = h.llm_configured
    originalText.value = p.original_text
    showSource.value = !p.segments.length
    const active = jobs.find((j) => ['queued', 'running'].includes(j.status))
    if (active) track(active)
  } catch (err) {
    fail(err)
  }
}

async function update(body: Parameters<typeof api.projects.update>[1]) {
  try {
    setProject(await api.projects.update(props.id, body))
  } catch (e) {
    fail(e)
  }
}

async function runPreprocess() {
  if (!project.value || !originalText.value.trim()) return
  if (segments.value.length) {
    const ok = await confirmDialog({
      title: '重新预处理？',
      message: '会替换现有全部片段，并删除已生成的音频。替换前的分段会保留一份，可以撤销。',
      confirmText: '重新预处理',
    })
    if (!ok) return
  }
  preprocessing.value = true
  error.value = ''
  notices.value = []
  try {
    await api.projects.update(props.id, { original_text: originalText.value })
    const result = await api.text.preprocess(originalText.value, project.value.mode as Mode, useLlm.value && llmReady.value, project.value.subject as Subject)
    setProject(await api.projects.replaceSegments(props.id, result.segments))
    dismissedSnapshot.value = ''
    notices.value = result.warnings
    toast(result.used_llm ? `已用云端 LLM 分为 ${result.segments.length} 段` : `已用规则分为 ${result.segments.length} 段`)
    showSource.value = false
  } catch (e) {
    fail(e)
  } finally {
    preprocessing.value = false
  }
}

function track(j: Job) {
  job.value = j
  clearInterval(timer)
  timer = window.setInterval(poll, 1000)
}

async function poll() {
  if (!job.value) return
  try {
    const prev = job.value
    job.value = await api.jobs.get(prev.id)
    if (job.value.done + job.value.failed !== prev.done + prev.failed || !jobActive.value) {
      setProject(await api.projects.get(props.id))
    }
    if (!jobActive.value) {
      clearInterval(timer)
      if (job.value.status === 'completed') toast(job.value.failed ? `生成结束，${job.value.failed} 段失败` : '全部生成完成', job.value.failed ? 'error' : 'ok')
    }
  } catch (e) {
    clearInterval(timer)
    fail(e)
  }
}

async function generateAll() {
  error.value = ''
  try {
    track(await api.projects.generate(props.id))
  } catch (e) {
    fail(e)
  }
}

async function regenerate(seg: Segment) {
  error.value = ''
  try {
    track(seg.current_audio_id ? await api.segments.regenerate(seg.id) : await api.projects.generate(props.id, [seg.id]))
  } catch (e) {
    fail(e)
  }
}

async function cancel() {
  if (!job.value) return
  try {
    job.value = await api.jobs.cancel(job.value.id)
  } catch (e) {
    fail(e)
  }
}

async function exportAs(format: ExportFormat) {
  if (!project.value) return
  exporting.value = format
  try {
    await api.projects.export(props.id, format, project.value.title)
  } catch (e) {
    fail(e)
  } finally {
    exporting.value = ''
  }
}

function onUpdated(seg: Segment) {
  if (!project.value) return
  const i = project.value.segments.findIndex((s) => s.id === seg.id)
  if (i >= 0) project.value.segments[i] = seg
  lastSig = signature(project.value)
}

function saveTitle(e: Event) {
  const title = (e.target as HTMLInputElement).value.trim()
  if (title && title !== project.value?.title) update({ title })
}

onMounted(() => {
  load()
  watchTimer = window.setInterval(watchExternal, 4000)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  clearInterval(watchTimer)
})
</script>

<template>
  <div v-if="project" class="page editor">
    <router-link to="/projects" class="back small">← 全部文稿</router-link>
    <input class="title" :value="project.title" aria-label="文稿标题" @change="saveTitle" />

    <div class="settings">
      <label class="field">音色
        <select :value="project.voice_id ?? ''" @change="update({ voice_id: Number(($event.target as HTMLSelectElement).value) || null })">
          <option value="">（未选择）</option>
          <option v-for="v in voices" :key="v.id" :value="v.id">{{ v.name }}（{{ v.references.length }} 段参考）</option>
        </select>
      </label>
      <label class="field">引擎
        <select :value="project.engine_id ?? ''" @change="update({ engine_id: ($event.target as HTMLSelectElement).value || null })">
          <option value="">默认</option>
          <option v-for="e in engines" :key="e.id" :value="e.id" :disabled="!e.available">{{ e.name }}{{ e.available ? '' : '（不可用）' }}</option>
        </select>
      </label>
      <label class="field">预处理模式
        <select :value="project.mode" @change="update({ mode: ($event.target as HTMLSelectElement).value as Mode })">
          <option value="conservative">保守：只调断句、停顿、读音</option>
          <option value="natural">自然口语：允许口语化</option>
        </select>
      </label>
      <label class="field" title="决定 ∥、Ω 等符号的读法；修改后重新预处理或编辑片段时生效">内容领域
        <select :value="project.subject" @change="update({ subject: ($event.target as HTMLSelectElement).value as Subject })">
          <option value="general">通用</option>
          <option value="math">数学：∥ 读平行于，Ω 读奥米伽</option>
          <option value="electrical">电学：∥ 读并，Ω 读欧</option>
        </select>
      </label>
      <div v-if="engine" class="faint small caps">
        {{ engine.name }} · 语速{{ engine.capabilities.speed_control ? '原生' : '后处理' }} ·
        读音控制{{ engine.capabilities.pinyin_input ? '支持' : '不支持' }} ·
        语气靠{{ engine.capabilities.emotion_control === 'reference' ? '参考录音' : '模型控制' }}
      </div>
    </div>

    <div class="stack">
      <Transition name="fade">
        <div v-if="undoVisible && lastSnapshot" class="notice info undo">
          <span>
            分段由<b>{{ SOURCE_LABELS[lastSnapshot.source] ?? lastSnapshot.source }}</b>于{{ ago(lastSnapshot.created_at) }}整体替换，替换前共 {{ lastSnapshot.segment_count }} 段。
          </span>
          <span class="spacer" />
          <button class="btn small" :disabled="restoring || jobActive" @click="restore">{{ restoring ? '恢复中…' : '撤销' }}</button>
          <button class="btn small ghost" aria-label="不再提示" @click="dismissedSnapshot = lastSnapshot.created_at">×</button>
        </div>
      </Transition>
      <div v-if="voiceProblem" class="warn">{{ voiceProblem }}</div>
      <div v-if="error" class="error row">{{ error }} <span class="spacer" /><button class="btn small link" @click="error = ''">关闭</button></div>
      <div v-for="n in notices" :key="n" class="warn">{{ n }}</div>

      <section class="card source">
        <div class="row">
          <h2>原文</h2>
          <span v-if="segments.length && !showSource" class="muted small">{{ project.original_text.length }} 字</span>
          <div class="spacer" />
          <button v-if="segments.length" class="btn small ghost" @click="showSource = !showSource">{{ showSource ? '收起' : '展开' }}</button>
        </div>
        <template v-if="showSource">
          <textarea v-model="originalText" rows="10" placeholder="粘贴需要配音的文稿……" />
          <div class="row">
            <label class="check small" :class="{ faint: !llmReady }">
              <input v-model="useLlm" type="checkbox" :disabled="!llmReady" />
              用云端 LLM 断句、判断语气
              <router-link v-if="!llmReady" :to="{ name: 'settings', query: { tab: 'llm' } }">（未配置，去设置）</router-link>
            </label>
            <div class="spacer" />
            <button class="btn primary" :disabled="preprocessing || jobActive || !originalText.trim()" @click="runPreprocess">
              {{ preprocessing ? '处理中…' : segments.length ? '重新预处理' : '智能预处理' }}
            </button>
          </div>
          <p class="tip small muted">
            也可以在 AI 对话里处理：配置好 <router-link :to="{ name: 'settings', query: { tab: 'ai' } }">AI 接入</router-link> 后，
            对 AI 说「用 DubDesk 处理文稿《{{ project.title }}》」，结果会自动出现在这里。
          </p>
        </template>
      </section>

      <section v-if="segments.length" class="toolbar">
        <div class="row">
          <h2>片段</h2>
          <span class="muted small">已生成 {{ doneCount }} / {{ segments.length }}<template v-if="qcSummary"> · {{ qcSummary }}</template></span>
          <div class="spacer" />
          <template v-if="jobActive">
            <span class="badge running">{{ STATUS_LABELS[job!.status] }} {{ job!.done + job!.failed }}/{{ job!.total }}</span>
            <span v-if="etaText" class="muted small">{{ etaText }}</span>
            <button class="btn small" @click="cancel">取消</button>
          </template>
          <button class="btn primary" :disabled="jobActive || !!voiceProblem" @click="generateAll">生成全部</button>
          <div class="export row">
            <button class="btn" :disabled="!!exporting || doneCount < segments.length" :title="doneCount < segments.length ? '全部片段生成后才能导出' : ''" @click="exportAs('wav')">{{ exporting === 'wav' ? '导出中…' : '导出 WAV' }}</button>
            <button class="btn" :disabled="!!exporting || doneCount < segments.length" @click="exportAs('mp3')">MP3</button>
            <button
              class="btn"
              :disabled="!!exporting || doneCount < segments.length"
              title="整篇音频、按页时间轴（manifest.json）、SRT 字幕和分段音频，供剪辑或其他程序使用"
              @click="exportAs('package')"
            >
              {{ exporting === 'package' ? '打包中…' : '交付包' }}
            </button>
          </div>
        </div>
        <label v-if="doneCount" class="check small filter" title="回检未通过、未回检，或有多音字、字母等风险提示的片段">
          <input v-model="onlySuspicious" type="checkbox" /> 只看需要试听的（{{ listenCount }} 段）
        </label>
        <div v-if="job && (jobActive || job.failed)" class="progress"><div :style="{ width: progress + '%' }" /></div>
        <div v-if="job && job.failed" class="error small">{{ job.failed }} 段生成失败：{{ job.error }}</div>
      </section>

      <SegmentCard
        v-for="seg in visibleSegments"
        :key="seg.id"
        :segment="seg"
        :locked="jobActive"
        :pinyin-supported="!!engine?.capabilities.pinyin_input"
        @updated="onUpdated"
        @regenerate="regenerate"
        @error="(m: string) => (error = m)"
      />
      <div v-if="onlySuspicious && !visibleSegments.length" class="empty small">没有需要试听的片段 🎉</div>
    </div>
  </div>
  <div v-else class="page">
    <div v-if="error" class="error">{{ error }}</div>
    <div v-else class="stack">
      <div class="skeleton" style="height: 44px; width: 40%" />
      <div class="skeleton" style="height: 64px" />
      <div class="skeleton" style="height: 160px" />
      <div class="skeleton" style="height: 120px" />
    </div>
  </div>
</template>

<style scoped>
.back { color: var(--muted); }
.title { display: block; width: 100%; font-family: var(--font-serif); font-size: 34px; line-height: 1.25; padding: 4px 0; margin: 8px 0 20px; border: none; border-bottom: 1px solid transparent; border-radius: 0; background: transparent; }
.title:hover { border-bottom-color: var(--border); }
.title:focus { border-bottom-color: var(--text); box-shadow: none; }
.settings { display: flex; flex-wrap: wrap; gap: 16px 20px; align-items: flex-end; padding-bottom: 24px; margin-bottom: 24px; border-bottom: 1px solid var(--border); }
.caps { flex: 1; min-width: 200px; text-align: right; }
.source { padding: 18px 22px; display: flex; flex-direction: column; gap: 12px; }
.tip { margin: 0; }
.toolbar { position: sticky; top: 0; z-index: 5; background: var(--bg); padding: 14px 0 12px; margin-top: 28px !important; display: flex; flex-direction: column; gap: 10px; border-bottom: 1px solid var(--border); }
.export { gap: 4px; }
.filter { align-self: flex-start; }
.undo b { font-weight: 600; margin: 0 2px; }
@media (max-width: 860px) {
  .title { font-size: 26px; }
  .toolbar { top: 52px; }
  .caps { text-align: left; }
}
</style>
