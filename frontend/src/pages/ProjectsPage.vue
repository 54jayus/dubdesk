<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, errorMessage, type McpSettings, type ProjectListItem, type Voice } from '../api/client'
import { confirmDialog, toast } from '../ui'
import MenuButton from '../components/MenuButton.vue'
import { projectStage, STAGES, type Stage } from '../projectStage'

const router = useRouter()
const projects = ref<ProjectListItem[]>([])
const voices = ref<Voice[]>([])
const mcp = ref<McpSettings | null>(null)
const loaded = ref(false)
const error = ref('')
const title = ref('')
const creating = ref(false)
const search = ref('')
const stage = ref<Stage | 'all'>('all')

const stageCounts = computed(() => {
  const counts = new Map<Stage, number>()
  for (const p of projects.value) counts.set(projectStage(p).stage, (counts.get(projectStage(p).stage) ?? 0) + 1)
  return counts
})
const stageChips = computed(() => STAGES.filter((s) => stageCounts.value.get(s.key)))

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return projects.value.filter(
    (p) => (!q || p.title.toLowerCase().includes(q)) && (stage.value === 'all' || projectStage(p).stage === stage.value),
  )
})

// 新手引导：三步各自是否完成
const steps = computed(() => [
  { done: voices.value.some((v) => v.references.length), title: '建一个音色', text: '上传说话人 8–15 秒的参考录音并填写逐字稿。', to: '/voices', action: '去上传' },
  { done: projects.value.length > 0, title: '新建文稿', text: '粘贴文稿，一键预处理成带语气、停顿的片段。', to: '', action: '' },
  { done: !!mcp.value?.recent_calls.length, title: '接入 AI 助手（可选）', text: '在 Claude、Codex、opencode 的对话里直接处理文稿。', to: '/settings?tab=ai', action: '去配置' },
])
const showGuide = computed(() => loaded.value && steps.value.some((s, i) => !s.done && i < 2))

async function load() {
  try {
    ;[projects.value, voices.value] = await Promise.all([api.projects.list(), api.voices.list()])
    mcp.value = await api.settings.mcp().catch(() => null)
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

async function create() {
  if (!title.value.trim()) return
  creating.value = true
  try {
    const p = await api.projects.create({
      title: title.value.trim(),
      original_text: '',
      mode: 'conservative',
      voice_id: voices.value[0]?.id ?? null,
      engine_id: null,
      subject: 'general',
      segments: [],
    })
    router.push({ name: 'project', params: { id: p.id } })
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    creating.value = false
  }
}

async function remove(p: ProjectListItem) {
  const ok = await confirmDialog({ title: `删除「${p.title}」？`, message: '文稿、片段和全部生成的音频都会删除，无法撤销。', confirmText: '删除', danger: true })
  if (!ok) return
  try {
    await api.projects.remove(p.id)
    toast('已删除')
    await load()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

const voiceName = (id: number | null) => voices.value.find((v) => v.id === id)?.name ?? '未选择音色'
function fmt(s: string) {
  const d = new Date(s)
  const days = Math.floor((Date.now() - d.getTime()) / 86400000)
  if (days < 1) return d.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit' })
  if (days < 7) return `${days} 天前`
  return d.toLocaleDateString('zh-CN')
}
const pct = (p: ProjectListItem) => (p.segment_count ? Math.round(((p.done_count ?? 0) / p.segment_count) * 100) : 0)

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div>
        <h1>文稿</h1>
        <p class="lead">每篇文稿分成若干片段，逐段合成、质检，最后导出整段音频。</p>
      </div>
    </header>

    <form class="create" @submit.prevent="create">
      <input v-model="title" placeholder="新文稿标题，例如：产品介绍 第 1 集" aria-label="新文稿标题" />
      <button class="btn primary" :disabled="creating || !title.trim()">{{ creating ? '创建中…' : '新建文稿' }}</button>
    </form>

    <div v-if="error" class="error">{{ error }}</div>

    <section v-if="showGuide" class="guide">
      <div class="eyebrow">开始使用</div>
      <ol>
        <li v-for="(s, i) in steps" :key="i" :class="{ done: s.done }">
          <span class="num">{{ s.done ? '✓' : i + 1 }}</span>
          <div>
            <div class="st-title">{{ s.title }}</div>
            <div class="muted small">{{ s.text }}</div>
            <router-link v-if="s.to && !s.done" :to="s.to" class="small">{{ s.action }} →</router-link>
          </div>
        </li>
      </ol>
    </section>

    <div v-if="!loaded" class="list">
      <div v-for="i in 3" :key="i" class="skeleton" style="height: 64px; margin-bottom: 8px" />
    </div>
    <template v-else-if="projects.length">
      <div class="list-head row">
        <span class="muted small">{{ projects.length }} 篇</span>
        <nav v-if="stageChips.length > 1" class="row stages" aria-label="按进度筛选">
          <button type="button" class="stage-chip" :class="{ on: stage === 'all' }" @click="stage = 'all'">全部</button>
          <button
            v-for="c in stageChips"
            :key="c.key"
            type="button"
            class="stage-chip"
            :class="{ on: stage === c.key }"
            :title="c.hint"
            @click="stage = stage === c.key ? 'all' : c.key"
          >{{ c.label }} {{ stageCounts.get(c.key) }}</button>
        </nav>
        <div class="spacer" />
        <input v-if="projects.length > 6" v-model="search" class="search" placeholder="搜索标题" aria-label="搜索文稿" />
      </div>
      <ul class="list">
        <li v-for="p in filtered" :key="p.id">
          <router-link :to="{ name: 'project', params: { id: p.id } }" class="item">
            <div class="main">
              <div class="t">{{ p.title }}</div>
              <div class="faint small">{{ voiceName(p.voice_id ?? null) }} · {{ fmt(p.updated_at) }}</div>
            </div>
            <div class="prog">
              <span class="small stage" :class="projectStage(p).stage">{{ projectStage(p).text }}</span>
              <div v-if="p.segment_count" class="progress"><div :style="{ width: pct(p) + '%' }" /></div>
            </div>
          </router-link>
          <MenuButton
            class="ghost more"
            :aria-label="`${p.title} 的更多操作`"
            :items="[{ label: '删除文稿…', danger: true, run: () => remove(p) }]"
          />
        </li>
        <li v-if="!filtered.length" class="empty small">没有符合条件的文稿</li>
      </ul>
    </template>
    <div v-else-if="!showGuide" class="empty">
      <h2>还没有文稿</h2>
      <p>在上方输入标题，新建第一篇。</p>
    </div>
  </div>
</template>

<style scoped>
.create { display: flex; gap: 10px; margin: 28px 0 32px; }
.create input { flex: 1; padding: 10px 14px; font-size: 15px; }
.guide { border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); padding: 20px 0 24px; margin-bottom: 32px; }
.guide ol { list-style: none; padding: 0; margin: 14px 0 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 24px; }
.guide li { display: flex; gap: 12px; }
.guide li.done { opacity: 0.55; }
.num { flex: none; width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--border-strong); display: grid; place-items: center; font-family: var(--font-serif); font-size: 14px; }
.guide li.done .num { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.st-title { font-family: var(--font-serif); font-size: 16px; margin-bottom: 2px; }
.list-head { margin-bottom: 6px; }
.search { width: 200px; padding: 5px 10px; }
.list { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--border); }
.list li { position: relative; border-bottom: 1px solid var(--border); }
.item { display: flex; align-items: center; gap: 24px; padding: 16px 80px 16px 4px; color: var(--text); transition: background 0.15s, padding 0.25s var(--ease-out); }
.item:hover { text-decoration: none; background: var(--surface-2); padding-left: 14px; }
.main { flex: 1; min-width: 0; }
.t { font-family: var(--font-serif); font-size: 18px; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.prog { width: 160px; display: flex; flex-direction: column; gap: 6px; align-items: flex-end; }
.prog .progress { width: 100%; }
.list li > .menu-wrap { position: absolute; right: 4px; top: 50%; transform: translateY(-50%); }
.more { opacity: 0.6; font-size: 16px; line-height: 1; padding: 4px 10px; }
.list li:hover .more, .more:focus-visible, .more[aria-expanded='true'] { opacity: 1; }
.stages { gap: 4px; margin-left: 12px; flex-wrap: wrap; }
.stage-chip { border: 1px solid var(--border); background: none; color: var(--muted); border-radius: 999px; padding: 1px 10px; font: inherit; font-size: 12.5px; cursor: pointer; }
.stage-chip:hover { border-color: var(--border-strong); color: var(--text); }
.stage-chip.on { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.stage { color: var(--muted); white-space: nowrap; }
.stage.generate { color: var(--warn); }
.stage.listen { color: var(--accent); }
.stage.exported { color: var(--ok); }
@media (max-width: 760px) {
  .create { flex-direction: column; }
  .item { flex-direction: column; align-items: flex-start; gap: 8px; padding-right: 64px; }
  .prog { width: 100%; align-items: flex-start; }
  .more { opacity: 0.85; }
}
</style>
