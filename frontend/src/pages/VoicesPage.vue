<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, errorMessage, STYLE_LABELS, type Style, type Voice, type VoiceReference } from '../api/client'
import { confirmDialog, toast } from '../ui'

const voices = ref<Voice[]>([])
const error = ref('')
const form = reactive({ name: '', description: '', consent_note: '' })
const uploads = reactive<Record<number, { file: File | null; transcript: string; style: Style; busy: boolean }>>({})

function uploadState(id: number) {
  if (!uploads[id]) uploads[id] = { file: null, transcript: '', style: 'explanation', busy: false }
  return uploads[id]
}

async function load() {
  try {
    voices.value = await api.voices.list()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function create() {
  if (!form.name.trim()) return
  try {
    await api.voices.create({ name: form.name.trim(), description: form.description, consent_note: form.consent_note, default_speed: 1, engine_id: null })
    form.name = form.description = form.consent_note = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function saveVoice(v: Voice, field: 'name' | 'description' | 'consent_note', value: string) {
  if (value === v[field]) return
  try {
    await api.voices.update(v.id, { [field]: value })
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function removeVoice(v: Voice) {
  if (!(await confirmDialog({ title: `删除音色「${v.name}」？`, message: '全部参考录音都会删除，无法撤销。使用这个音色的文稿需要重新选择音色。', confirmText: '删除', danger: true }))) return
  try {
    await api.voices.remove(v.id)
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
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function removeRef(v: Voice, r: VoiceReference) {
  if (!(await confirmDialog({ title: '删除这段参考录音？', confirmText: '删除', danger: true }))) return
  try {
    await api.voices.removeRef(v.id, r.id)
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
    <div v-if="error" class="error">{{ error }} <button class="btn small link" @click="error = ''">关闭</button></div>

    <form class="card new row" @submit.prevent="create">
      <label class="field">名称<input v-model="form.name" placeholder="例如：主播小林" /></label>
      <label class="field" style="flex: 1">授权说明<input v-model="form.consent_note" placeholder="谁的声音、授权范围、日期" /></label>
      <button class="btn primary" :disabled="!form.name.trim()">新建音色</button>
    </form>

    <div v-if="!voices.length" class="empty">
      <h2>还没有音色</h2>
      <p>在上面填写名称和授权说明，新建第一个音色，再上传参考录音。</p>
    </div>
    <div v-for="v in voices" :key="v.id" class="card voice stack">
      <div class="row">
        <input class="vname" :value="v.name" @change="saveVoice(v, 'name', ($event.target as HTMLInputElement).value)" />
        <div class="spacer" />
        <button class="btn small danger" @click="removeVoice(v)">删除音色</button>
      </div>
      <label class="field">授权说明
        <input :value="v.consent_note" placeholder="未填写" @change="saveVoice(v, 'consent_note', ($event.target as HTMLInputElement).value)" />
      </label>

      <table>
        <thead><tr><th style="width: 110px">语气</th><th>逐字稿</th><th style="width: 280px">试听</th><th style="width: 150px"></th></tr></thead>
        <tbody>
          <tr v-for="r in v.references" :key="r.id">
            <td>
              <select :value="r.style" @change="patchRef(v, r, { style: ($event.target as HTMLSelectElement).value as Style })">
                <option v-for="(label, key) in STYLE_LABELS" :key="key" :value="key">{{ label }}</option>
              </select>
            </td>
            <td>
              <textarea :value="r.transcript" rows="2" placeholder="录音内容的逐字稿" @change="patchRef(v, r, { transcript: ($event.target as HTMLTextAreaElement).value })" />
              <div v-for="w in r.warnings" :key="w" class="warn small">{{ w }}</div>
            </td>
            <td>
              <audio controls preload="none" :src="api.voices.refAudioUrl(v.id, r.id)" />
              <div class="muted small">{{ r.duration.toFixed(1) }} 秒 · {{ r.sample_rate }} Hz</div>
            </td>
            <td style="text-align: right">
              <span v-if="r.is_default" class="badge done">默认</span>
              <button v-else class="btn small" @click="patchRef(v, r, { is_default: true })">设为默认</button>
              <button class="btn small danger" @click="removeRef(v, r)">删除</button>
            </td>
          </tr>
          <tr v-if="!v.references.length"><td colspan="4" class="muted">还没有参考录音</td></tr>
        </tbody>
      </table>

      <div class="row upload">
        <input type="file" accept=".wav,.mp3,.flac,.m4a,.ogg" @change="uploadState(v.id).file = ($event.target as HTMLInputElement).files?.[0] ?? null" />
        <select v-model="uploadState(v.id).style">
          <option v-for="(label, key) in STYLE_LABELS" :key="key" :value="key">{{ label }}</option>
        </select>
        <input v-model="uploadState(v.id).transcript" placeholder="逐字稿（强烈建议填写）" style="flex: 1; min-width: 200px" />
        <button class="btn primary" :disabled="!uploadState(v.id).file || uploadState(v.id).busy" @click="upload(v)">
          {{ uploadState(v.id).busy ? '上传中…' : '上传参考录音' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.new { padding: 16px 20px; align-items: flex-end; gap: 12px; }
.voice { padding: 20px 24px; }
.vname { font-family: var(--font-serif); font-size: 20px; border-color: transparent; background: transparent; }
.vname:hover { border-color: var(--border); }
.upload { border-top: 1px dashed var(--border); padding-top: 12px; }
</style>
