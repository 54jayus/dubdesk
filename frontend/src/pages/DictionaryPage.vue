<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, errorMessage, type DictEntry, type DictEntryIn, type DictEntryPatch, type EntryKind } from '../api/client'
import { confirmDialog, confirmEx, pinyinMarks, toast } from '../ui'

const entries = ref<DictEntry[]>([])
const loaded = ref(false)
const search = ref('')
const error = ref('')
const info = ref('')
const form = reactive({ kind: 'pinyin' as EntryKind, word: '', pinyin: '', reading: '', category: '', note: '' })
const KIND_LABELS: Record<string, string> = { pinyin: '多音字拼音', reading: '读法替换' }

async function load() {
  try {
    entries.value = await api.dictionary.list(search.value.trim())
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

async function create() {
  error.value = ''
  const word = form.word.trim()
  if (!word) return
  try {
    await api.dictionary.create({
      ...form,
      word,
      pinyin: form.pinyin.trim(),
      reading: form.reading.trim(),
      category: form.category.trim() || '通用',
      note: form.note.trim(),
      enabled: true,
      priority: 0,
    })
    toast(`已添加「${word}」`)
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
    toast('已更新词条')
  } catch (e) {
    error.value = errorMessage(e)
    await load()
  }
}

async function remove(entry: DictEntry) {
  if (!(await confirmDialog({ title: `删除词条「${entry.word}」？`, confirmText: '删除', danger: true }))) return
  try {
    await api.dictionary.remove(entry.id)
    toast('已删除')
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
  error.value = ''
  try {
    const parsed = JSON.parse(await file.text()) as unknown
    if (!Array.isArray(parsed)) {
      error.value = 'JSON 格式不正确：根节点应为词条数组'
      return
    }
    const items = parsed as DictEntryIn[]
    const { ok, checked: overwrite } = await confirmEx({
      title: `导入 ${items.length} 条词条？`,
      message: file.name,
      confirmText: '导入',
      checkbox: '覆盖已存在的同名词条（不勾选则跳过）',
    })
    if (!ok) return
    const res = await api.dictionary.import(items, overwrite)
    info.value = `导入 ${res.imported} 条` + (res.errors.length ? `，${res.errors.length} 条有误：${res.errors.slice(0, 5).join('；')}` : '')
    await load()
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function exportJson() {
  try {
    await api.dictionary.export()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

function clearSearch() {
  search.value = ''
  void load()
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
        <label class="btn">导入 JSON<input type="file" accept=".json" class="sr-only" @change="importFile" /></label>
        <button class="btn" @click="exportJson">导出 JSON</button>
      </div>
    </header>
    <details class="muted small help">
      <summary>两种词条怎么填</summary>
      词典按「词」匹配，优先级高于规则和 LLM。有两种词条：
      <b>多音字拼音</b>：只为模型读错的多音字词添加，生成时只给词里的多音字加标注，单音字和「一」「不」保留原字。读音写带声调数字的拼音，音节用空格分隔，例如「重根」写作 <code>chong2 gen1</code>，ü 可写作 v。
      <b>读法替换</b>：在规范化之前把整词换成要读的文字，用于术语、缩写、英文词，例如 <code>HOLD</code> → <code>hold</code>（按单词读，而不是逐字母读）、<code>Modbus</code> → <code>mod bus</code>。
      添加前请查证标准读法（词典、国家标准、术语规范），并在备注里写明出处，不要只凭录音。
    </details>
    <div v-if="error" class="error row">{{ error }} <span class="spacer" /><button class="btn small link" @click="error = ''">关闭</button></div>
    <div v-if="info" class="warn row">{{ info }} <span class="spacer" /><button class="btn small link" @click="info = ''">关闭</button></div>

    <form class="card row add" @submit.prevent="create">
      <select v-model="form.kind" aria-label="词条类型">
        <option value="pinyin">多音字拼音</option>
        <option value="reading">读法替换</option>
      </select>
      <input v-model="form.word" :placeholder="form.kind === 'pinyin' ? '词语，如 重根' : '原词，如 HOLD'" aria-label="词语" style="width: 140px" />
      <input v-if="form.kind === 'pinyin'" v-model="form.pinyin" placeholder="chong2 gen1" aria-label="多音字拼音" style="width: 200px" />
      <input v-else v-model="form.reading" placeholder="读作，如 hold" aria-label="读作" style="width: 200px" />
      <input v-model="form.category" placeholder="分类（默认通用）" aria-label="分类" style="width: 130px" />
      <input v-model="form.note" placeholder="备注（出处或说明）" aria-label="备注" class="note-in" />
      <button class="btn primary" :disabled="!form.word.trim() || !(form.kind === 'pinyin' ? form.pinyin.trim() : form.reading.trim())">添加</button>
    </form>

    <div class="row">
      <input v-model="search" placeholder="搜索词语、读法或备注" aria-label="搜索词条" style="width: 260px" @keyup.enter="load" />
      <button class="btn" @click="load">搜索</button>
      <button v-if="search" class="btn ghost" @click="clearSearch">清空</button>
      <span v-if="loaded" class="muted small" style="margin-left: auto">共 {{ entries.length }} 条</span>
    </div>

    <div v-if="!loaded" class="stack">
      <div class="skeleton" style="height: 240px" />
    </div>
    <div v-else class="card table-wrap">
      <table class="dict-table">
        <thead>
          <tr>
            <th style="width: 112px">词语</th>
            <th style="width: 92px">类型</th>
            <th style="min-width: 210px">读音 / 读作</th>
            <th style="width: 96px">分类</th>
            <th style="min-width: 240px">备注</th>
            <th style="width: 52px">启用</th>
            <th style="width: 68px"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in entries" :key="e.id" :class="{ disabled: !e.enabled }">
            <td class="word">{{ e.word }}</td>
            <td class="small nowrap">{{ KIND_LABELS[e.kind] ?? e.kind }}</td>
            <td>
              <input v-if="e.kind === 'reading'" :value="e.reading" :aria-label="`${e.word} 读作`" class="full" @change="patch(e, { reading: ($event.target as HTMLInputElement).value })" />
              <div v-else class="py-cell">
                <input :value="e.pinyin" :aria-label="`${e.word} 拼音`" class="full" @change="patch(e, { pinyin: ($event.target as HTMLInputElement).value })" />
                <span v-if="e.pinyin" class="faint small">{{ pinyinMarks(e.pinyin) }}</span>
              </div>
            </td>
            <td><input :value="e.category" :aria-label="`${e.word} 分类`" class="full" @change="patch(e, { category: ($event.target as HTMLInputElement).value })" /></td>
            <td><input :value="e.note" :title="e.note" :aria-label="`${e.word} 备注`" class="full" @change="patch(e, { note: ($event.target as HTMLInputElement).value })" /></td>
            <td><input type="checkbox" :checked="e.enabled" :aria-label="`启用 ${e.word}`" @change="patch(e, { enabled: ($event.target as HTMLInputElement).checked })" /></td>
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
.note-in { flex: 1; min-width: 160px; }
.help summary { cursor: pointer; }
.help { max-width: 760px; }
.dict-table { min-width: 760px; }
.word { font-weight: 500; white-space: nowrap; }
.full { width: 100%; }
.py-cell { display: flex; flex-direction: column; gap: 2px; }
tr.disabled td { opacity: 0.5; }
code { background: var(--surface-2); padding: 0 4px; border-radius: 4px; }
</style>
