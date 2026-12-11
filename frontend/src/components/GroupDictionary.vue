<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, errorMessage, type GroupDictEntry, type GroupDictEntryPatch } from '../api/client'
import { confirmDialog, pinyinMarks, toast } from '../ui'

/** 项目专用读音：只在本项目的文稿里生效，同一个词整条替换全局词典的。 */
const props = defineProps<{ groupId: number }>()
const emit = defineEmits<{ applied: [] }>()

const entries = ref<GroupDictEntry[]>([])
const loaded = ref(false)
const busy = ref(false)
const form = reactive({ kind: 'reading' as 'pinyin' | 'reading', word: '', value: '', note: '' })

// 已有片段里含项目词条的段数：用来提示「用到已有片段」
const affected = computed(() => entries.value.filter((e) => e.enabled).reduce((n, e) => n + (e.segment_count ?? 0), 0))

async function load() {
  try {
    entries.value = await api.groups.dictionary(props.groupId)
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    loaded.value = true
  }
}

async function add() {
  const word = form.word.trim()
  const value = form.value.trim()
  if (!word || !value) return
  busy.value = true
  try {
    const e = await api.groups.addEntry(props.groupId, {
      word, kind: form.kind, note: form.note.trim(),
      ...(form.kind === 'pinyin' ? { pinyin: value } : { reading: value }),
    })
    entries.value = [...entries.value, e].sort((a, b) => a.word.localeCompare(b.word))
    form.word = form.value = form.note = ''
    toast(e.segment_count ? `已添加「${e.word}」：本项目已有 ${e.segment_count} 段含这个词，点「用到已有片段」重新标注` : `已添加「${e.word}」`)
  } catch (err) {
    toast(errorMessage(err), 'error')
  } finally {
    busy.value = false
  }
}

async function patch(e: GroupDictEntry, body: GroupDictEntryPatch) {
  try {
    const out = await api.groups.updateEntry(props.groupId, e.id, body)
    entries.value = entries.value.map((x) => (x.id === e.id ? out : x))
  } catch (err) {
    toast(errorMessage(err), 'error')
    await load()
  }
}

async function remove(e: GroupDictEntry) {
  const ok = await confirmDialog({
    title: `删除项目读音「${e.word}」？`,
    message: '之后本项目按全局词典处理这个词。已标注过的片段不会自动改回。',
    confirmText: '删除',
    danger: true,
  })
  if (!ok) return
  try {
    await api.groups.removeEntry(props.groupId, e.id)
    entries.value = entries.value.filter((x) => x.id !== e.id)
  } catch (err) {
    toast(errorMessage(err), 'error')
  }
}

async function apply() {
  const ok = await confirmDialog({
    title: '用项目读音重新标注已有片段？',
    message: `本项目有 ${affected.value} 段含这些词。会按项目读音重算它们的朗读文本和读音标注（片段自己的读法替换和提醒保留），变了的片段需要重新生成。`,
    confirmText: '重新标注',
  })
  if (!ok) return
  busy.value = true
  try {
    const r = await api.groups.applyDictionary(props.groupId)
    toast(r.updated ? `已重新标注 ${r.updated} 段（${r.project_ids?.length ?? 0} 篇），点「生成全部」更新音频` : '已有片段都已经是项目读音，不用改')
    emit('applied')
    await load()
  } catch (err) {
    toast(errorMessage(err), 'error')
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="gdict">
    <div class="row head">
      <h2>项目读音</h2>
      <span class="muted small">只在本项目生效，同一个词优先于全局「发音词典」。适合这个题材特有的术语、缩写。</span>
    </div>
    <form class="row add" @submit.prevent="add">
      <select v-model="form.kind" aria-label="词条类型">
        <option value="reading">读法替换</option>
        <option value="pinyin">多音字拼音</option>
      </select>
      <input v-model="form.word" maxlength="50" :placeholder="form.kind === 'reading' ? '原词，如 ECMO' : '词语，如 重症'" aria-label="词语" class="w-word" />
      <input v-model="form.value" maxlength="200" :placeholder="form.kind === 'reading' ? '读作，如 E C M O' : '拼音，如 zhong4 zheng4'" aria-label="读音或读法" class="w-value" />
      <input v-model="form.note" maxlength="500" placeholder="出处或说明（选填）" aria-label="备注" class="w-note" />
      <button class="btn small" :disabled="busy || !form.word.trim() || !form.value.trim()">添加</button>
    </form>
    <ul v-if="entries.length" class="list">
      <li v-for="e in entries" :key="e.id" class="row" :class="{ off: !e.enabled }">
        <span class="word">{{ e.word }}</span>
        <span class="faint small">→</span>
        <input
          v-if="e.kind === 'reading'"
          :value="e.reading"
          class="val"
          :aria-label="`${e.word} 读作`"
          @change="patch(e, { reading: ($event.target as HTMLInputElement).value })"
        />
        <span v-else class="row py">
          <input :value="e.pinyin" class="val" :aria-label="`${e.word} 拼音`" @change="patch(e, { pinyin: ($event.target as HTMLInputElement).value })" />
          <span class="faint small">{{ pinyinMarks(e.pinyin) }}</span>
        </span>
        <span v-if="e.global_entry" class="badge plain" :title="`全局词典里是「${e.global_entry}」，本项目用这一条`">替换全局</span>
        <span class="muted small nowrap">{{ e.segment_count }} 段含此词</span>
        <div class="spacer" />
        <label class="row small muted nowrap enable"><input type="checkbox" :checked="e.enabled" :aria-label="`启用 ${e.word}`" @change="patch(e, { enabled: ($event.target as HTMLInputElement).checked })" />启用</label>
        <button type="button" class="btn small ghost" :aria-label="`删除 ${e.word}`" title="删除" @click="remove(e)">×</button>
      </li>
    </ul>
    <p v-else-if="loaded" class="muted small tip">还没有项目读音。比如医学科普里的 ECMO、PICC，可以在这里统一读法，不影响其他项目。</p>
    <div v-if="entries.length" class="row foot">
      <span class="faint small">新加的读音在预处理、编辑片段时生效；已有片段需要重新标注。</span>
      <div class="spacer" />
      <button type="button" class="btn small" :disabled="busy || !affected" @click="apply">用到已有片段{{ affected ? `（${affected} 段）` : '' }}</button>
    </div>
  </section>
</template>

<style scoped>
.gdict { display: flex; flex-direction: column; gap: 12px; }
.head { gap: 12px; align-items: baseline; }
.head h2 { margin: 0; font-family: var(--font-serif); font-weight: 400; font-size: 20px; }
.add { gap: 6px; }
.w-word { width: 120px; }
.w-value { width: 170px; }
.w-note { flex: 1; min-width: 120px; }
.list { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--border); }
.list li { gap: 10px; padding: 8px 2px; border-bottom: 1px solid var(--border); flex-wrap: nowrap; }
.list li.off { opacity: 0.5; }
.word { font-weight: 600; min-width: 64px; }
.val { width: 150px; padding: 3px 8px; }
.py { gap: 6px; flex-wrap: nowrap; }
.tip { margin: 0; }
.foot { gap: 8px; }
.enable { gap: 4px; flex-wrap: nowrap; }
@media (max-width: 760px) {
  .list li { flex-wrap: wrap; }
}
</style>
