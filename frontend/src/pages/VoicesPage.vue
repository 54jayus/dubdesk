<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, errorMessage, STYLE_LABELS, type Style, type Voice, type VoiceReference } from '../api/client'
import AudioPlayer from '../components/AudioPlayer.vue'
import { confirmDialog, toast } from '../ui'

const voices = ref<Voice[]>([])
const loaded = ref(false)
const error = ref('')
const form = reactive({ name: '', consent_note: '' })
// 音色多时默认收起，只展开正在编辑的；只有一个音色时直接展开
const expanded = ref(new Set<number>())
const search = ref('')
const filteredVoices = computed(() => {
  const q = search.value.trim().toLowerCase()
  return q ? voices.value.filter((v) => `${v.name} ${v.consent_note}`.toLowerCase().includes(q)) : voices.value
})
function toggle(id: number) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}
const isOpen = (v: Voice) => expanded.value.has(v.id) || voices.value.length === 1
const defaultRef = (v: Voice) => v.references.find((r) => r.is_default) ?? v.references[0] ?? null
/** 已有参考录音的语气，按语气表顺序 */
const coveredStyles = (v: Voice) => Object.keys(STYLE_LABELS).filter((k) => v.references.some((r) => r.style === k))

const uploads = reactive<Record<number, { file: File | null; transcript: string; style: Style; busy: boolean }>>({})

function uploadState(id: number) {
  if (!uploads[id]) uploads[id] = { file: null, transcript: '', style: 'explanation', busy: false }
  return uploads[id]
}

function onPickFile(vId: number, e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0] ?? null
  uploadState(vId).file = file
  // 立即清空 input.value，允许之后重选同名文件
  input.value = ''
}

async function load() {
  try {
    voices.value = await api.voices.list()
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

async function create() {
  if (!form.name.trim()) return
  try {
    const v = await api.voices.create({ name: form.name.trim(), description: '', consent_note: form.consent_note, default_speed: 1, engine_id: null })
    toast(`已新建音色「${form.name.trim()}」，接着上传参考录音`)
    form.name = form.consent_note = ''
    await load()
    expanded.value = new Set([...expanded.value, v.id])
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function saveVoice(v: Voice, field: 'name' | 'consent_note', value: string) {
  if (value === v[field]) return
  if (field === 'name' && !value.trim()) {
    await load()
    return
  }
  try {
    await api.voices.update(v.id, { [field]: field === 'name' ? value.trim() : value })
    toast('已保存')
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function removeVoice(v: Voice) {
  if (!(await confirmDialog({ title: `删除音色「${v.name}」？`, message: '全部参考录音都会删除，无法撤销。使用这个音色的文稿需要重新选择音色。', confirmText: '删除', danger: true }))) return
  try {
    await api.voices.remove(v.id)
    toast('已删除音色')
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function upload(v: Voice) {
  const st = uploadState(v.id)
  if (!st.file) return
  const fd = new FormData()
  fd.append('file', st.file)
  fd.append('transcript', st.transcript)
  fd.append('style', st.style)
  st.busy = true
  error.value = ''
  try {
    await api.voices.upload(v.id, fd)
    toast('参考录音已上传')
    st.file = null
    st.transcript = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    st.busy = false
  }
}

async function patchRef(v: Voice, r: VoiceReference, body: { transcript?: string; style?: Style; is_default?: boolean }) {
  try {
    await api.voices.updateRef(v.id, r.id, body)
    toast(body.is_default ? '已设为默认参考录音' : '已保存')
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function removeRef(v: Voice, r: VoiceReference) {
  if (!(await confirmDialog({ title: '删除这段参考录音？', confirmText: '删除', danger: true }))) return
  try {
    await api.voices.removeRef(v.id, r.id)
    toast('已删除参考录音')
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

onMounted(load)
</script>

<template>
  <div class="page stack">
    <header class="page-head">
      <div>
        <h1>音色</h1>
        <p class="lead">
          每个音色由若干段参考录音组成。建议每段 8–15 秒、安静环境、无背景音乐，并填写逐字稿；按语气分别录制（讲解、强调、提问、总结），生成时会按片段语气自动选用对应的参考录音。
        </p>
      </div>
    </header>
    <div v-if="error" class="error row">{{ error }} <span class="spacer" /><button class="btn small link" @click="error = ''">关闭</button></div>

    <form class="card new row" @submit.prevent="create">
      <label class="field name-field">名称<input v-model="form.name" placeholder="例如：主播小林" /></label>
      <label class="field consent-field">授权说明<input v-model="form.consent_note" placeholder="谁的声音、授权范围、日期" /></label>
      <button class="btn primary" :disabled="!form.name.trim()">新建音色</button>
    </form>

    <div v-if="!loaded" class="stack">
      <div class="skeleton" style="height: 220px" />
    </div>
    <div v-else-if="!voices.length" class="empty">
      <h2>还没有音色</h2>
      <p>在上面填写名称和授权说明，新建第一个音色，再上传参考录音。</p>
    </div>
    <template v-else>
    <div v-if="voices.length > 5" class="row list-head">
      <span class="muted small">{{ voices.length }} 个音色</span>
      <div class="spacer" />
      <input v-model="search" class="search" placeholder="搜索名称或授权说明" aria-label="搜索音色" />
    </div>
    <div v-if="search && !filteredVoices.length" class="empty small">没有匹配的音色</div>
    <div v-for="v in filteredVoices" :key="v.id" class="card voice" :class="{ open: isOpen(v) }">
      <div class="summary">
        <component
          :is="voices.length > 1 ? 'button' : 'div'"
          :type="voices.length > 1 ? 'button' : undefined"
          class="summary-main"
          :class="{ clickable: voices.length > 1 }"
          :aria-expanded="voices.length > 1 ? isOpen(v) : undefined"
          @click="voices.length > 1 && toggle(v.id)"
        >
          <span class="line1">
            <span v-if="voices.length > 1" class="caret" aria-hidden="true">{{ isOpen(v) ? '▾' : '▸' }}</span>
            <span class="sname">{{ v.name }}</span>
          </span>
          <span class="line2 small">
            <span v-if="v.references.length" class="muted">{{ v.references.length }} 段参考：{{ coveredStyles(v).map((k) => STYLE_LABELS[k]).join('、') }}</span>
            <span v-else class="badge warning plain">还没有参考录音</span>
            <span v-if="!isOpen(v)" class="faint consent">{{ v.consent_note || '未填写授权说明' }}</span>
          </span>
        </component>
        <AudioPlayer v-if="!isOpen(v) && defaultRef(v)" compact class="quick" :src="api.voices.refAudioUrl(v.id, defaultRef(v)!.id)" :duration="defaultRef(v)!.duration" title="试听默认参考录音" />
      </div>

      <div v-if="isOpen(v)" class="stack detail">
      <div class="row">
        <label class="field grow">名称
          <input :value="v.name" aria-label="音色名称" @change="saveVoice(v, 'name', ($event.target as HTMLInputElement).value)" />
        </label>
        <button class="btn small danger" @click="removeVoice(v)">删除音色</button>
      </div>
      <label class="field">授权说明
        <input :value="v.consent_note" placeholder="未填写" @change="saveVoice(v, 'consent_note', ($event.target as HTMLInputElement).value)" />
      </label>

      <div class="refs">
        <div class="ref-head">
          <span>语气</span>
          <span>逐字稿</span>
          <span>试听</span>
          <span style="text-align: right">操作</span>
        </div>
        <div v-for="r in v.references" :key="r.id" class="ref-row">
          <div class="ref-style">
            <select :value="r.style" aria-label="参考录音语气" @change="patchRef(v, r, { style: ($event.target as HTMLSelectElement).value as Style })">
              <option v-for="(label, key) in STYLE_LABELS" :key="key" :value="key">{{ label }}</option>
            </select>
          </div>
          <div class="ref-text">
            <textarea :value="r.transcript" rows="3" placeholder="录音内容的逐字稿" aria-label="逐字稿" @change="patchRef(v, r, { transcript: ($event.target as HTMLTextAreaElement).value })" />
            <div v-for="(w, i) in r.warnings" :key="`${i}-${w}`" class="warn small">{{ w }}</div>
          </div>
          <div class="ref-audio">
            <AudioPlayer class="ref-player" :src="api.voices.refAudioUrl(v.id, r.id)" :duration="r.duration" />
            <div class="muted small">{{ r.duration.toFixed(1) }} 秒 · {{ r.sample_rate }} Hz</div>
          </div>
          <div class="ref-actions">
            <span v-if="r.is_default" class="badge done">默认</span>
            <button v-else class="btn small" @click="patchRef(v, r, { is_default: true })">设为默认</button>
            <button class="btn small danger" @click="removeRef(v, r)">删除</button>
          </div>
        </div>
        <div v-if="!v.references.length" class="muted small ref-empty">还没有参考录音</div>
      </div>

      <div class="row upload">
        <label class="btn file-pick">
          选择音频文件
          <input type="file" accept=".wav,.mp3,.flac,.m4a,.ogg" class="sr-only" @change="onPickFile(v.id, $event)" />
        </label>
        <span v-if="uploadState(v.id).file" class="chip">
          {{ uploadState(v.id).file!.name }}
          <button type="button" aria-label="取消选择文件" @click="uploadState(v.id).file = null">×</button>
        </span>
        <select v-model="uploadState(v.id).style" aria-label="上传录音语气">
          <option v-for="(label, key) in STYLE_LABELS" :key="key" :value="key">{{ label }}</option>
        </select>
        <input v-model="uploadState(v.id).transcript" placeholder="逐字稿（强烈建议填写）" aria-label="逐字稿" class="upload-text" />
        <button class="btn primary" :disabled="!uploadState(v.id).file || uploadState(v.id).busy" @click="upload(v)">
          {{ uploadState(v.id).busy ? '上传中…' : '上传参考录音' }}
        </button>
      </div>
      </div>
    </div>
    </template>
  </div>
</template>

<style scoped>
.new { padding: 16px 20px; align-items: flex-end; gap: 12px; }
.name-field { min-width: 180px; }
.consent-field { flex: 1; min-width: 220px; }
.voice { padding: 14px 24px; }
.voice.open { padding-bottom: 20px; }
.list-head { align-items: center; }
.search { width: 220px; padding: 5px 10px; }
.summary { display: flex; align-items: center; gap: 14px; min-height: 40px; }
.summary-main { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 2px; background: none; border: none; padding: 0; text-align: left; color: var(--text); font: inherit; }
.summary-main.clickable { cursor: pointer; }
.line1 { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
.line2 { display: flex; gap: 12px; min-width: 0; padding-left: 18px; white-space: nowrap; }
.caret { width: 12px; color: var(--faint); }
.sname { font-family: var(--font-serif); font-size: 19px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.consent { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.quick { flex: 0 0 auto; }
.detail { margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--border); }
.grow { flex: 1; }

.refs { border-top: 1px solid var(--border); }
.ref-head, .ref-row {
  display: grid;
  grid-template-columns: 84px minmax(220px, 1fr) 256px 150px;
  gap: 14px;
  align-items: start;
  padding: 12px 6px;
  border-bottom: 1px solid var(--border);
}
.ref-head { font-size: 12.5px; color: var(--faint); letter-spacing: 0.04em; padding: 10px 6px; }
.ref-row:last-child { border-bottom: none; }
.ref-row:hover { background: var(--surface-2); }
.ref-text { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.ref-audio { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.ref-player { width: 100%; min-width: 0; }
.ref-actions { display: flex; align-items: center; justify-content: flex-end; gap: 6px; flex-wrap: nowrap; }
.ref-empty { padding: 16px 6px; }

.upload { border-top: 1px dashed var(--border); padding-top: 14px; align-items: center; }
.upload select, .upload input, .upload .btn { height: 36px; }
.upload-text { flex: 1; min-width: 200px; }

@media (max-width: 860px) {
  .voice { padding: 12px 16px; }
  .summary { flex-wrap: wrap; gap: 8px 12px; }
  .summary-main { flex-basis: 100%; }
  .consent { display: none; }
  .line2 { padding-left: 0; }
  .ref-head { display: none; }
  .ref-row {
    grid-template-columns: 1fr auto;
    grid-template-areas: 'style actions' 'text text' 'audio audio';
    gap: 10px;
    padding: 14px 4px;
  }
  .ref-row:hover { background: transparent; }
  .ref-style { grid-area: style; }
  .ref-actions { grid-area: actions; }
  .ref-text { grid-area: text; }
  .ref-audio { grid-area: audio; }
  .upload-text { min-width: 100%; }
}
</style>
