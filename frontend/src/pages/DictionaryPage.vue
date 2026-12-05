<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, errorMessage, type DictEntry, type DictEntryIn, type DictEntryPatch, type EntryKind } from '../api/client'
import { confirmDialog, confirmEx, toast } from '../ui'

const entries = ref<DictEntry[]>([])
const search = ref('')
const error = ref('')
const info = ref('')
const form = reactive({ kind: 'pinyin' as EntryKind, word: '', pinyin: '', reading: '', category: '数学', note: '' })
const KIND_LABELS: Record<string, string> = { pinyin: '多音字拼音', reading: '读法替换' }

async function load() {
  try {
    entries.value = await api.dictionary.list(search.value.trim())
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function create() {
  error.value = ''
  try {
    await api.dictionary.create({ ...form, enabled: true, priority: 0 })
    toast(`已添加「${form.word}」`)
    form.word = form.pinyin = form.reading = form.note = ''
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function patch(entry: DictEntry, body: DictEntryPatch) {
  error.value = ''
  try {
    Object.assign(entry, await api.dictionary.update(entry.id, body))
  } catch (e) {
    error.value = errorMessage(e)
    await load()
  }
}

async function remove(entry: DictEntry) {
  if (!(await confirmDialog({ title: `删除词条「${entry.word}」？`, confirmText: '删除', danger: true }))) return
  try {
    await api.dictionary.remove(entry.id)
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function importFile(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const items = JSON.parse(await file.text()) as DictEntryIn[]
    const { ok, checked: overwrite } = await confirmEx({ title: `导入 ${items.length} 条词条？`, message: file.name, confirmText: '导入', checkbox: '覆盖已存在的同名词条（不勾选则跳过）' })
    if (!ok) return
    const res = await api.dictionary.import(items, overwrite)
    info.value = `导入 ${res.imported} 条` + (res.errors.length ? `，${res.errors.length} 条有误：${res.errors.slice(0, 5).join('；')}` : '')
    await load()
  } catch (err) {
    error.value = errorMessage(err)
  }
}

onMounted(load)
</script>

<template>
  <div class="page stack">
    <header class="page-head">
      <div>
        <h1>发音词典</h1>
        <p class="lead">对所有文稿生效的读音规则。多音字大多由模型按上下文读对，片段里有提示时先试听；只有反复出现、又总被读错的词才需要加进来。</p>
      </div>
      <div class="spacer" />
      <div class="row">
        <label class="btn">导入 JSON<input type="file" accept=".json" hidden @change="importFile" /></label>
        <button class="btn" @click="api.dictionary.export()">导出 JSON</button>
      </div>
    </header>
    <details class="muted small help">
      <summary>两种词条怎么填</summary>
      词典按「词」匹配，优先级高于规则和 LLM。有两种词条：
      <b>多音字拼音</b>：只为模型读错的多音字词添加，生成时只给词里的多音字加标注，单音字和「一」「不」保留原字。读音写带声调数字的拼音，音节用空格分隔，例如「重根」写作 <code>chong2 gen1</code>，ü 可写作 v。
      <b>读法替换</b>：在规范化之前把整词换成要读的文字，用于术语、缩写、英文词，例如 <code>HOLD</code> → <code>hold</code>（按单词读，而不是逐字母读）、<code>Modbus</code> → <code>mod bus</code>。
      添加前请查证标准读法（词典、国家标准、术语规范），并在备注里写明出处，不要只凭录音。
    </details>
    <div v-if="error" class="error">{{ error }}</div>
    <div v-if="info" class="warn">{{ info }}</div>

    <form class="card row add" @submit.prevent="create">
      <select v-model="form.kind">
        <option value="pinyin">多音字拼音</option>
        <option value="reading">读法替换</option>
      </select>
      <input v-model="form.word" :placeholder="form.kind === 'pinyin' ? '词语，如 重根' : '原词，如 HOLD'" style="width: 140px" />
      <input v-if="form.kind === 'pinyin'" v-model="form.pinyin" placeholder="chong2 gen1" style="width: 200px" />
      <input v-else v-model="form.reading" placeholder="读作，如 hold" style="width: 200px" />
      <input v-model="form.category" placeholder="分类" style="width: 100px" />
      <input v-model="form.note" placeholder="备注" style="flex: 1" />
      <button class="btn primary" :disabled="!form.word || !(form.kind === 'pinyin' ? form.pinyin : form.reading)">添加</button>
    </form>

    <div class="row">
      <input v-model="search" placeholder="搜索词语、读法或备注" style="width: 260px" @keyup.enter="load" />
      <button class="btn" @click="load">搜索</button>
    </div>
    <div class="card">
      <table>
        <thead><tr><th>词语</th><th>类型</th><th>读音 / 读作</th><th>分类</th><th>备注</th><th>启用</th><th></th></tr></thead>
        <tbody>
          <tr v-for="e in entries" :key="e.id" :class="{ disabled: !e.enabled }">
            <td>{{ e.word }}</td>
            <td class="small">{{ KIND_LABELS[e.kind] ?? e.kind }}</td>
            <td>
              <input v-if="e.kind === 'reading'" :value="e.reading" @change="patch(e, { reading: ($event.target as HTMLInputElement).value })" />
              <input v-else :value="e.pinyin" @change="patch(e, { pinyin: ($event.target as HTMLInputElement).value })" />
            </td>
            <td><input :value="e.category" style="width: 90px" @change="patch(e, { category: ($event.target as HTMLInputElement).value })" /></td>
            <td><input :value="e.note" style="width: 100%" @change="patch(e, { note: ($event.target as HTMLInputElement).value })" /></td>
            <td><input type="checkbox" :checked="e.enabled" @change="patch(e, { enabled: ($event.target as HTMLInputElement).checked })" /></td>
            <td style="text-align: right"><button class="btn small danger" @click="remove(e)">删除</button></td>
          </tr>
          <tr v-if="!entries.length"><td colspan="7" class="empty small">{{ search ? '没有匹配的词条' : '词典是空的。生成时片段里出现多音字提示、试听确实读错了，再把词加进来。' }}</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.add { padding: 14px 20px; }
.help summary { cursor: pointer; }
.help { max-width: 760px; }
tr.disabled td { opacity: 0.5; }
code { background: var(--surface-2); padding: 0 4px; border-radius: 4px; }
</style>
