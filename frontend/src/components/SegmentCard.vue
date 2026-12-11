<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { api, EMO_MODE_LABELS, emotionSummary, errorMessage, needsListening, QC_LABELS, STATUS_LABELS, STYLE_LABELS, type EmoMode, type RiskHint, type Role, type Segment, type SegmentAudio, type SegmentPatch, type Style } from '../api/client'
import { buildSegmentPieces, type QCDiff } from '../segmentPieces'
import { pinyinMarks, toast } from '../ui'
import AudioPlayer from './AudioPlayer.vue'
import EmotionEditor from './EmotionEditor.vue'

/** roles：情景剧文稿传入角色列表，显示「谁说」；讲课文稿不传 */
const props = defineProps<{ segment: Segment; locked: boolean; pinyinSupported: boolean; current?: boolean; roles?: Role[] | null }>()
const emit = defineEmits<{ updated: [Segment]; regenerate: [Segment]; error: [string]; ended: [Segment]; played: [Segment] }>()

const STYLE_EMOTION: Record<string, string> = {
  explanation: 'calm', question: 'curious', emphasis: 'emphatic', example: 'friendly', reasoning: 'steady', summary: 'confident',
}

const cardEl = ref<HTMLElement | null>(null)
const mainPlayer = ref<InstanceType<typeof AudioPlayer> | null>(null)
const draft = ref('')
const saving = ref(false)
const showVersions = ref(false)
const versions = ref<SegmentAudio[]>([])
const addingPron = ref(false)
const showSettings = ref(false)
/** 文字保存后显示「已保存 · 撤销」几秒；撤销回到保存前的文字 */
const savedText = ref<{ prev: string } | null>(null)
let savedTimer: ReturnType<typeof setTimeout> | undefined
const pronWord = ref('')
const pronPinyin = ref('')
/** 重新生成前的音频：版本列表里标为「上一版」，可以一键用回 */
const prevAudioId = ref<number | null>(null)

watch(
  () => props.segment,
  (s) => {
    draft.value = s.source_text || s.text
  },
  { immediate: true },
)

async function loadVersions() {
  try {
    versions.value = await api.segments.versions(props.segment.id)
  } catch (e) {
    emit('error', errorMessage(e))
  }
}

watch(
  () => props.segment.current_audio_id,
  () => {
    if (showVersions.value) void loadVersions()
  },
)

const spokenDiffers = computed(() => props.segment.text !== (props.segment.source_text || props.segment.text))
// 自动重试用完仍未通过时，服务端按差异给出的改法建议
const advice = computed(() => (props.segment.current_audio?.qc?.advice ?? []) as string[])
const asr = computed(() => (props.segment.current_audio?.qc?.asr ?? null) as null | { status: string; text: string; diffs: QCDiff[] })
const diffs = computed(() => asr.value?.diffs ?? [])
const pieces = computed(() => buildSegmentPieces(props.segment.text, props.segment.hints ?? [], diffs.value))
const showSpoken = computed(() => spokenDiffers.value || (props.segment.hints?.length ?? 0) > 0 || diffs.value.length > 0)

/** 带建议读音的提示（多音字），逐条列出并提供一键锁定 */
const readingHints = computed(() => (props.segment.hints ?? []).filter((h) => h.locks?.length))
const lockedPinyin = (word: string) => props.segment.pronunciations.find((p) => p.word === word)?.pinyin ?? null

function hintTitle(h: RiskHint) {
  const opts = (h.locks ?? []).map((l) => {
    const syllables = l.pinyin.trim().split(/\s+/)
    const idx = l.word.indexOf(h.text)
    return pinyinMarks(idx >= 0 && syllables[idx] ? syllables[idx] : l.pinyin)
  })
  return opts.length === 1 ? `「${h.text}」这里应读 ${opts[0]}` : `「${h.text}」可能读 ${opts.join(' 或 ')}`
}

function lock(word: string, pinyin: string) {
  const rest = props.segment.pronunciations.filter((p) => p.word !== word)
  void patch({ pronunciations: [...rest, { word, pinyin }] }, props.pinyinSupported
    ? `已锁定「${word}」读 ${pinyinMarks(pinyin)}，重新生成后生效`
    : `已标记「${word}」读 ${pinyinMarks(pinyin)}（当前引擎不支持读音控制）`)
}

// 试听：听过没问题就标记，片段从「需要试听」里去掉；重新生成或换版本后自动清掉
const canMarkListened = computed(() => needsListening(props.segment) && props.segment.qc_state !== 'review')
const listened = computed(() => props.segment.qc_ack && !!props.segment.current_audio_id && props.segment.qc_state !== 'confirmed')

async function markListened(ack: boolean) {
  if (!(await patch({ qc_ack: ack }))) return
  if (ack) toast(`第 ${props.segment.idx + 1} 段已标为听过`, 'ok', { action: { label: '撤销', run: () => void patch({ qc_ack: false }) } })
}

/** 卡片左边框：一眼看出哪些段要处理 */
const stateClass = computed(() => {
  const s = props.segment
  if (s.status === 'failed' || s.qc_state === 'review') return 'st-fail'
  if (s.audio_stale) return 'st-stale'
  if (needsListening(s)) return 'st-listen'
  return ''
})
/** 折叠按钮上的情绪说明：默认（按风格、默认强度）时不显示 */
const emotionLabel = computed(() => {
  const s = props.segment
  const mode = (s.emo_mode ?? 'style') as EmoMode
  if (mode === 'style' && s.emo_weight == null) return ''
  const what = mode === 'vector' ? emotionSummary(s.emo_vector, 1) || EMO_MODE_LABELS.vector
    : mode === 'text' ? (s.emo_text ? `「${s.emo_text.length > 8 ? s.emo_text.slice(0, 8) + '…' : s.emo_text}」` : '按台词')
      : '按风格'
  return s.emo_weight != null ? `${what} ×${s.emo_weight}` : what
})
const SPEED_PRESETS = [0.9, 1, 1.1]
const PAUSE_PRESETS = [300, 600, 1000]

const allWarnings = computed(() => [...props.segment.warnings, ...(props.segment.current_audio?.warnings ?? [])])

/** 保存修改。改动让音频变旧时（文字、读音、语气、语速），提示条上直接带「重新生成」 */
async function patch(body: SegmentPatch, message?: string): Promise<boolean> {
  saving.value = true
  const wasStale = props.segment.audio_stale
  try {
    const seg = await api.segments.update(props.segment.id, body)
    emit('updated', seg)
    const becameStale = seg.audio_stale && !wasStale
    if (becameStale) {
      toast(message ?? `第 ${seg.idx + 1} 段已修改，重新生成后生效`, 'ok', {
        action: { label: '重新生成', run: () => emit('regenerate', seg) },
      })
    } else if (message) {
      toast(message)
    }
    return true
  } catch (e) {
    emit('error', errorMessage(e))
    return false
  } finally {
    saving.value = false
  }
}

async function patchNumber(field: 'speed' | 'pause_after_ms', min: number, max: number, e: Event) {
  const input = e.target as HTMLInputElement
  const raw = input.value.trim()
  const val = Number(raw)
  const fallback = props.segment[field]
  if (!raw || Number.isNaN(val) || val < min || val > max) {
    toast(`请输入 ${min}–${max} 之间的数`, 'error')
    input.value = String(fallback)
    return
  }
  const normalized = field === 'pause_after_ms' ? Math.round(val) : val
  if (normalized === fallback) {
    input.value = String(fallback)
    return
  }
  const ok = await patch({ [field]: normalized })
  if (!ok) input.value = String(fallback)
}

async function saveText() {
  const t = draft.value.trim()
  const prev = props.segment.source_text || props.segment.text
  if (!t || t === prev) return
  if (!(await patch({ text: t, renormalize: true }))) return
  clearTimeout(savedTimer)
  savedText.value = { prev }
  savedTimer = setTimeout(() => (savedText.value = null), 6000)
}

async function undoText() {
  const prev = savedText.value?.prev
  savedText.value = null
  if (prev != null && (await patch({ text: prev, renormalize: true }))) toast(`第 ${props.segment.idx + 1} 段已恢复修改前的文字`)
}

function setPreset(field: 'speed' | 'pause_after_ms', value: number) {
  if (props.segment[field] !== value) void patch({ [field]: value })
}

function setStyle(e: Event) {
  const style = (e.target as HTMLSelectElement).value as Style
  patch({ style, emotion: STYLE_EMOTION[style] })
}

function setRole(e: Event) {
  const v = (e.target as HTMLSelectElement).value
  patch({ role_id: v ? Number(v) : null })
}
const roleIndex = computed(() => props.roles?.findIndex((r) => r.id === props.segment.role_id) ?? -1)

function removePron(word: string) {
  patch({ pronunciations: props.segment.pronunciations.filter((p) => p.word !== word) })
}

// 读法替换：生僻词换同音常用字朗读（谵妄 → 沾旺），字幕仍显示原文
const readings = computed(() => props.segment.readings ?? [])
const addingReading = ref(false)
const readingWord = ref('')
const readingText = ref('')

function removeReading(word: string) {
  patch({ readings: readings.value.filter((r) => r.word !== word) })
}

async function addReading() {
  const word = readingWord.value.trim()
  const reading = readingText.value.trim()
  if (!word || !reading) return
  const ok = await patch({ readings: [...readings.value.filter((r) => r.word !== word), { word, reading }] })
  if (!ok) return
  addingReading.value = false
  readingWord.value = ''
  readingText.value = ''
}

function addPron() {
  const word = pronWord.value.trim()
  const pinyin = pronPinyin.value.trim()
  if (!word || !pinyin) return
  const rest = props.segment.pronunciations.filter((p) => p.word !== word)
  patch({ pronunciations: [...rest, { word, pinyin }] })
  addingPron.value = false
  pronWord.value = ''
  pronPinyin.value = ''
}

async function toggleVersions() {
  showVersions.value = !showVersions.value
  if (showVersions.value) await loadVersions()
}

async function selectVersion(v: SegmentAudio) {
  try {
    emit('updated', await api.segments.selectVersion(props.segment.id, v.id))
  } catch (e) {
    emit('error', errorMessage(e))
  }
}

/** 用回重新生成前的那一版；新版本还在列表里，可以再换回来 */
async function usePrevious() {
  const v = versions.value.find((x) => x.id === prevAudioId.value)
  if (!v) return
  const newer = props.segment.current_audio_id
  await selectVersion(v)
  prevAudioId.value = newer
  toast(`第 ${props.segment.idx + 1} 段已用回上一版`)
}

function playAudio() {
  cardEl.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  mainPlayer.value?.play()
}

/** 重新生成完成：展开版本列表（新版本排第一、标出上一版），并播放新音频 */
async function showNewVersion(prev: number | null) {
  prevAudioId.value = prev
  if (prev != null) {
    showVersions.value = true
    await loadVersions()
  }
  await nextTick()
  playAudio()
}

/** 快捷键用：播放 / 暂停（还没播放过时从头播） */
function togglePlay() {
  cardEl.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  mainPlayer.value?.toggle()
}

/** 快捷键用：标为听过（待确认的片段即「确认无误」）。返回是否标上了 */
async function markHeard(): Promise<boolean> {
  if (props.locked || !(canMarkListened.value || props.segment.qc_state === 'review')) return false
  await markListened(true)
  return true
}

defineExpose({ playAudio, showNewVersion, togglePlay, markHeard })

const VERSION_QC: Record<string, string> = { pass: '回检通过', minor: '回检有单字差异', fail: '回检未通过', unchecked: '未回检', pending: '回检中' }

function versionQC(v: SegmentAudio) {
  const qc = (v.qc ?? {}) as { status?: string; asr?: { text?: string } | null }
  if (!qc.status) return null
  return { label: VERSION_QC[qc.status] ?? qc.status, heard: qc.asr?.text ?? '' }
}

const fmtTime = (s: string) => new Date(s).toLocaleTimeString('zh-CN', { hour12: false })
</script>

<template>
  <div ref="cardEl" class="seg card" :class="[stateClass, { saving, current }]">
    <div class="seg-head row">
      <span class="idx">{{ segment.idx + 1 }}</span>
      <span class="badge" :class="segment.status">{{ STATUS_LABELS[segment.status] ?? segment.status }}</span>
      <span v-if="segment.audio_stale" class="badge warning" title="文字、读音、语气、语速或音色改过，当前音频还是旧的；重新生成后才会用到新的设置">待重新生成</span>
      <span v-else-if="segment.qc_state" class="badge" :class="`qc-${segment.qc_state}`" :title="asr ? `识别：${asr.text}` : ''">{{ QC_LABELS[segment.qc_state] }}</span>
      <span v-if="listened && !segment.audio_stale" class="badge ok plain">✓ 已听</span>
      <select
        v-if="roles"
        class="speaker"
        :class="roleIndex >= 0 ? `role-${roleIndex % 6}` : 'narrator'"
        :value="segment.role_id ?? ''"
        :disabled="locked"
        aria-label="说话人"
        title="谁说这一段；改了之后需要重新生成"
        @change="setRole"
      >
        <option value="">旁白</option>
        <option v-for="r in roles" :key="r.id" :value="r.id">{{ r.name }}{{ r.voice_id ? '' : '（未选音色）' }}</option>
      </select>
      <select :value="segment.style" :disabled="locked" aria-label="语气" @change="setStyle">
        <option v-for="(label, key) in STYLE_LABELS" :key="key" :value="key">{{ label }}</option>
      </select>
      <button
        type="button"
        class="btn small ghost settings-toggle"
        :class="{ custom: segment.speed !== 1 || !!emotionLabel }"
        :aria-expanded="showSettings"
        title="语速、段后停顿、情绪、读音标注"
        @click="showSettings = !showSettings"
      >语速 {{ segment.speed }} · 停顿 {{ segment.pause_after_ms }}ms<template v-if="emotionLabel"> · 情绪 {{ emotionLabel }}</template> <span aria-hidden="true">{{ showSettings ? '▴' : '▾' }}</span></button>
      <div class="spacer" />
      <span v-if="segment.current_audio" class="muted small">{{ segment.current_audio.duration.toFixed(1) }} 秒</span>
    </div>

    <div v-if="showSettings" class="settings row small">
      <span class="muted">语速</span>
      <button v-for="v in SPEED_PRESETS" :key="v" type="button" class="btn small preset" :class="{ on: segment.speed === v }" :disabled="locked" @click="setPreset('speed', v)">{{ v.toFixed(1) }}</button>
      <input type="number" step="0.05" min="0.5" max="2" :value="segment.speed" :disabled="locked" aria-label="语速（0.5–2）" title="0.5–2"
        @change="patchNumber('speed', 0.5, 2, $event)" />
      <span class="sep" aria-hidden="true" />
      <span class="muted">段后停顿</span>
      <button v-for="v in PAUSE_PRESETS" :key="v" type="button" class="btn small preset" :class="{ on: segment.pause_after_ms === v }" :disabled="locked" @click="setPreset('pause_after_ms', v)">{{ v }}</button>
      <input type="number" step="50" min="0" max="5000" :value="segment.pause_after_ms" :disabled="locked" aria-label="段后停顿毫秒（0–5000）" title="0–5000 毫秒"
        @change="patchNumber('pause_after_ms', 0, 5000, $event)" /><span class="muted">ms</span>
      <span class="sep" aria-hidden="true" />
      <button v-if="!locked && !addingPron" type="button" class="btn small link" @click="addingPron = true">+ 标注读音</button>
      <button v-if="!locked && !addingReading" type="button" class="btn small link" title="模型不认识的生僻词换成同音常用字朗读，字幕仍显示原文" @click="addingReading = true">+ 换字朗读</button>
    </div>
    <EmotionEditor v-if="showSettings" :segment="segment" :locked="locked" @patch="patch" />

    <textarea v-model="draft" rows="2" :disabled="locked" aria-label="片段文本" @blur="saveText" />
    <div v-if="savedText" class="saved small" role="status">
      已保存<template v-if="segment.audio_stale">，重新生成后生效</template> ·
      <button type="button" class="btn small link" @click="undoText">撤销</button>
    </div>
    <div v-if="showSpoken" class="spoken small">
      <span class="muted">朗读文本：</span><span v-for="(p, i) in pieces" :key="i" :class="p.cls" :title="p.title">{{ p.text }}</span>
    </div>
    <ul v-if="readingHints.length" class="hints">
      <li v-for="h in readingHints" :key="`${h.kind}-${h.start}-${h.end}`" class="row small">
        <span class="hint-text">{{ hintTitle(h) }}</span>
        <span class="faint">听一下模型读得对不对，读错了就锁定：</span>
        <template v-for="l in h.locks" :key="l.word + l.pinyin">
          <span v-if="lockedPinyin(l.word) === l.pinyin" class="chip">✓ 已锁定 {{ l.word }} {{ pinyinMarks(l.pinyin) }}</span>
          <button v-else class="btn small" :disabled="locked" :title="pinyinSupported ? '只影响这一段，重新生成后生效' : '当前引擎不支持读音控制，只作校对标记'" @click="lock(l.word, l.pinyin)">
            锁定 {{ l.word }} {{ pinyinMarks(l.pinyin) }}
          </button>
        </template>
      </li>
    </ul>
    <div v-if="segment.qc_state === 'review' || segment.qc_state === 'confirmed'" class="qc row small">
      <span class="muted">识别结果：</span><span>{{ asr?.text || '（未识别）' }}</span>
      <span v-if="segment.current_audio?.qc?.audio_ok === false" class="muted">（音频指标异常，未做识别）</span>
      <div class="spacer" />
      <button v-if="segment.qc_state === 'review'" class="btn small" :disabled="locked" title="试听后确认没问题" @click="markListened(true)">确认无误</button>
      <button v-else class="btn small link" :disabled="locked" @click="patch({ qc_ack: false })">撤销确认</button>
    </div>
    <ul v-if="segment.qc_state === 'review' && advice.length" class="qc small muted" aria-label="改法建议">
      <li v-for="tip in advice" :key="tip">{{ tip }}</li>
    </ul>

    <!-- 没有读音标注时整行不占地方，「+ 标注读音」放到下方按钮里 -->
    <div v-if="segment.pronunciations.length || addingPron" class="row small prons">
      <span class="muted">读音：</span>
      <span v-for="p in segment.pronunciations" :key="p.word" class="chip">
        {{ p.word }} <span class="muted">{{ pinyinMarks(p.pinyin) }}</span>
        <button v-if="!locked" title="移除" :aria-label="`移除 ${p.word} 读音`" @click="removePron(p.word)">×</button>
      </span>
      <span v-if="segment.pronunciations.length && !pinyinSupported" class="muted">（当前引擎不支持读音控制，仅作校对提示）</span>
      <template v-if="addingPron">
        <input v-model="pronWord" placeholder="词语" aria-label="词语" style="width: 80px" />
        <input v-model="pronPinyin" placeholder="chong2 gen1" aria-label="带声调拼音" style="width: 120px" @keyup.enter="addPron" />
        <button class="btn small" @click="addPron">添加</button>
        <button class="btn small link" @click="addingPron = false">取消</button>
      </template>
      <button v-else-if="!locked" class="btn small link" @click="addingPron = true">+ 标注读音</button>
    </div>

    <div v-if="readings.length || addingReading" class="row small prons">
      <span class="muted" title="朗读时换成同音字，字幕和导出仍显示原文">读作：</span>
      <span v-for="r in readings" :key="r.word" class="chip">
        {{ r.word }} <span class="muted">→ {{ r.reading }}</span>
        <button v-if="!locked" title="移除" :aria-label="`移除 ${r.word} 的读法替换`" @click="removeReading(r.word)">×</button>
      </span>
      <template v-if="addingReading">
        <input v-model="readingWord" placeholder="原词，如 谵妄" aria-label="原词" style="width: 100px" />
        <input v-model="readingText" placeholder="同音字，如 沾旺" aria-label="朗读时换成" style="width: 100px" @keyup.enter="addReading" />
        <button class="btn small" @click="addReading">添加</button>
        <button class="btn small link" @click="addingReading = false">取消</button>
      </template>
    </div>

    <div v-for="(w, i) in allWarnings" :key="`${i}-${w}`" class="warn">{{ w }}</div>

    <div class="row audio-row">
      <AudioPlayer
        v-if="segment.current_audio_id"
        ref="mainPlayer"
        :key="segment.current_audio_id"
        class="seg-player"
        :src="api.audioUrl(segment.current_audio_id)"
        :duration="segment.current_audio?.duration ?? 0"
        @ended="emit('ended', segment)"
        @play="emit('played', segment)"
      />
      <span v-else class="muted small">尚未生成</span>
      <div class="spacer" />
      <div class="row seg-actions">
        <button v-if="canMarkListened" class="btn small" :disabled="locked" title="听过了，读得没问题：从「需要试听」里去掉" @click="markListened(true)">✓ 听过了</button>
        <button v-else-if="listened" class="btn small link" :disabled="locked" @click="markListened(false)">撤销已听</button>
        <button class="btn small" :class="{ primary: segment.audio_stale }" :disabled="locked" @click="emit('regenerate', segment)">{{ segment.current_audio_id ? '重新生成' : '生成' }}</button>
        <button v-if="segment.current_audio_id" class="btn small" @click="toggleVersions">{{ showVersions ? '收起版本' : '版本' }}</button>
      </div>
    </div>

    <div v-if="showVersions" class="versions">
      <div v-for="(v, i) in versions" :key="v.id" class="row small version" :class="{ current: v.id === segment.current_audio_id }">
        <span>#{{ v.id }}</span>
        <span class="muted">{{ fmtTime(v.created_at) }} · {{ v.engine_id }} · {{ v.duration.toFixed(1) }}秒 · 种子 {{ v.seed }}<template v-if="v.synth_seconds && v.duration > 0"> · 合成用时 {{ v.synth_seconds.toFixed(1) }} 秒（实时率 {{ (v.synth_seconds / v.duration).toFixed(2) }}）</template></span>
        <span v-if="versionQC(v)" class="muted" :title="versionQC(v)!.heard">{{ versionQC(v)!.label }}</span>
        <AudioPlayer compact :src="api.audioUrl(v.id)" :duration="v.duration" />
        <span v-if="v.id === segment.current_audio_id" class="badge done">当前{{ i === 0 && prevAudioId != null ? ' · 最新' : '' }}</span>
        <template v-else-if="v.id === prevAudioId">
          <span class="badge plain">上一版</span>
          <button class="btn small" @click="usePrevious">用回上一版</button>
        </template>
        <button v-else class="btn small" @click="selectVersion(v)">使用此版本</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.seg { padding: 16px 20px; display: flex; flex-direction: column; gap: 10px; transition: opacity 0.2s, border-color 0.2s; }
.seg:hover { border-color: var(--border-strong); }
/* 左边框标状态：红 = 失败或待确认，黄 = 改过待重新生成，绿 = 需要试听 */
.seg.st-fail { border-left: 3px solid var(--danger); }
.seg.st-stale { border-left: 3px solid var(--warn); }
.seg.st-listen { border-left: 3px solid var(--accent); }
.settings-toggle { font-size: 12.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.settings-toggle.custom { color: var(--text); font-weight: 500; }
.settings { gap: 6px; padding: 8px 10px; background: var(--surface-2); border-radius: var(--radius-s); }
.settings input { width: 72px; padding: 2px 6px; }
.settings .sep { width: 1px; align-self: stretch; background: var(--border); margin: 0 6px; }
.preset { min-width: 44px; font-variant-numeric: tabular-nums; }
.preset.on { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.saved { color: var(--ok); margin-top: -4px; }
.seg textarea { border-color: transparent; background: var(--surface-2); font-size: 15px; }
.seg textarea:hover { border-color: var(--border); }
.seg textarea:focus { background: var(--surface); }
.seg.saving { opacity: 0.7; }
/* 快捷键操作的那一段 */
.seg.current { box-shadow: 0 0 0 2px var(--ink); }
.idx { font-family: var(--font-serif); font-size: 18px; min-width: 28px; color: var(--faint); }
select { padding: 2px 6px; }
.speaker { font-weight: 600; border-left-width: 3px; }
.speaker.narrator { color: var(--muted); font-weight: normal; }
.speaker.role-0 { border-left-color: #c2410c; }
.speaker.role-1 { border-left-color: #1d4ed8; }
.speaker.role-2 { border-left-color: #15803d; }
.speaker.role-3 { border-left-color: #7e22ce; }
.speaker.role-4 { border-left-color: #b45309; }
.speaker.role-5 { border-left-color: #0e7490; }
.spoken { padding: 2px 0; line-height: 1.9; font-size: 13.5px; }
.prons { gap: 6px; }
.audio-row .seg-player { flex: 0 1 320px; min-width: 220px; }
.seg-actions { gap: 6px; }
.versions { border-top: 1px dashed var(--border); padding-top: 8px; display: flex; flex-direction: column; gap: 8px; }
.version.current { font-weight: 500; }
.hint-polyphone { --marker: var(--hl-warn); cursor: help; }
.hint-letters { --marker: var(--hl-info); cursor: help; }
.diff { --marker: var(--hl-danger); color: var(--danger); cursor: help; }
.hints { list-style: none; margin: 0; padding: 10px 12px; background: var(--warn-soft); border-radius: var(--radius-s); display: flex; flex-direction: column; gap: 6px; }
.hints .hint-text { color: var(--warn); font-weight: 500; }
.diff.extra { font-size: 12px; padding: 0 2px; margin: 0 1px; }
.qc { gap: 6px; }
@media (max-width: 760px) {
  .seg { padding: 14px 14px; }
  .audio-row .seg-player { flex: 1 1 100%; min-width: 0; width: 100%; }
}
</style>
