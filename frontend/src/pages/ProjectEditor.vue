<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import SegmentCard from '../components/SegmentCard.vue'
import { api, errorMessage, needsListening, STATUS_LABELS, type Engine, type Job, type Mode, type Project, type Subject, type Segment, type Voice } from '../api/client'

const props = defineProps<{ id: number }>()

const project = ref<Project | null>(null)
const voices = ref<Voice[]>([])
const engines = ref<Engine[]>([])
const job = ref<Job | null>(null)
const error = ref('')
const notices = ref<string[]>([])
const originalText = ref('')
const useLlm = ref(true)
const showSource = ref(false)
const preprocessing = ref(false)
const exporting = ref('')
let timer: number | undefined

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

function fail(e: unknown) {
  error.value = errorMessage(e)
}

async function load() {
  try {
    const [p, v, e, jobs] = await Promise.all([api.projects.get(props.id), api.voices.list(), api.engines(), api.projects.jobs(props.id)])
    project.value = p
    voices.value = v
    engines.value = e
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
    project.value = await api.projects.update(props.id, body)
  } catch (e) {
    fail(e)
  }
}

async function runPreprocess() {
  if (!project.value || !originalText.value.trim()) return
  if (segments.value.length && !confirm('重新预处理会替换现有全部片段，并删除已生成的音频。继续？')) return
  preprocessing.value = true
  error.value = ''
  notices.value = []
  try {
    await api.projects.update(props.id, { original_text: originalText.value })
    const result = await api.text.preprocess(originalText.value, project.value.mode as Mode, useLlm.value, project.value.subject as Subject)
    project.value = await api.projects.replaceSegments(props.id, result.segments)
    notices.value = [result.used_llm ? `已用云端 LLM 分为 ${result.segments.length} 段` : `已用规则分为 ${result.segments.length} 段`, ...result.warnings]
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
      project.value = await api.projects.get(props.id)
    }
    if (!jobActive.value) clearInterval(timer)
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

async function exportAs(format: 'wav' | 'mp3' | 'zip') {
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
}

function saveTitle(e: Event) {
  const title = (e.target as HTMLInputElement).value.trim()
  if (title && title !== project.value?.title) update({ title })
}

onMounted(load)
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div v-if="project" class="page stack">
    <div class="row">
      <router-link to="/projects" class="muted">← 文稿</router-link>
      <input class="title" :value="project.title" @change="saveTitle" />
    </div>

    <div class="card settings row">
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
      <div class="spacer" />
      <div v-if="engine" class="muted small caps">
        {{ engine.name }} ·
        语速{{ engine.capabilities.speed_control ? '原生' : '后处理' }} ·
        读音控制{{ engine.capabilities.pinyin_input ? '支持' : '不支持' }} ·
        语气靠{{ engine.capabilities.emotion_control === 'reference' ? '参考录音' : '模型控制' }}
      </div>
    </div>

    <div v-if="voiceProblem" class="warn">{{ voiceProblem }}</div>
    <div v-if="error" class="error">{{ error }} <button class="btn small link" @click="error = ''">关闭</button></div>
    <div v-for="n in notices" :key="n" class="warn">{{ n }}</div>

    <div class="card source">
      <div class="row">
        <h2>原文</h2>
        <button v-if="segments.length" class="btn small link" @click="showSource = !showSource">{{ showSource ? '收起' : '展开' }}</button>
      </div>
      <template v-if="showSource">
        <textarea v-model="originalText" rows="10" placeholder="粘贴需要配音的文稿……" />
        <div class="row">
          <label class="row small"><input v-model="useLlm" type="checkbox" /> 使用云端 LLM 智能断句与语气判断（未配置时自动改用规则）</label>
          <div class="spacer" />
          <button class="btn primary" :disabled="preprocessing || jobActive || !originalText.trim()" @click="runPreprocess">
            {{ preprocessing ? '处理中…' : segments.length ? '重新预处理' : '智能预处理' }}
          </button>
        </div>
      </template>
    </div>

    <div v-if="segments.length" class="card toolbar">
      <div class="row">
        <h2>片段</h2>
        <span class="muted">已生成 {{ doneCount }} / {{ segments.length }}<template v-if="qcSummary">：{{ qcSummary }}</template></span>
        <label v-if="doneCount" class="row small" title="回检未通过、未回检，或有多音字、字母等风险提示的片段">
          <input v-model="onlySuspicious" type="checkbox" /> 只看需要试听的（{{ listenCount }} 段）
        </label>
        <div class="spacer" />
        <template v-if="jobActive">
          <span class="badge running">{{ STATUS_LABELS[job!.status] }} {{ job!.done + job!.failed }}/{{ job!.total }}</span>
          <span v-if="etaText" class="muted small">{{ etaText }}</span>
          <button class="btn small" @click="cancel">取消</button>
        </template>
        <button class="btn primary" :disabled="jobActive || !!voiceProblem" @click="generateAll">生成全部</button>
        <button class="btn" :disabled="!!exporting || doneCount < segments.length" @click="exportAs('wav')">导出 WAV</button>
        <button class="btn" :disabled="!!exporting || doneCount < segments.length" @click="exportAs('mp3')">MP3</button>
        <button class="btn" :disabled="!!exporting || doneCount < segments.length" @click="exportAs('zip')">分段 ZIP</button>
      </div>
      <div v-if="job" class="progress" style="margin-top: 10px"><div :style="{ width: progress + '%' }" /></div>
      <div v-if="job && job.failed" class="error small" style="margin-top: 8px">{{ job.failed }} 段生成失败：{{ job.error }}</div>
    </div>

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
  </div>
  <div v-else class="page">
    <div v-if="error" class="error">{{ error }}</div>
    <p v-else class="muted">加载中…</p>
  </div>
</template>

<style scoped>
.title { font-size: 20px; font-weight: 600; border-color: transparent; background: transparent; flex: 1; }
.title:hover { border-color: var(--border); }
.settings { padding: 12px 16px; gap: 16px; align-items: flex-end; }
.caps { max-width: 360px; text-align: right; }
.source, .toolbar { padding: 14px 16px; display: flex; flex-direction: column; gap: 10px; }
</style>
