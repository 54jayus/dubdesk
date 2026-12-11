<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, errorMessage, type Group, type GroupSuggestion, type McpSettings, type ProjectListItem, type Voice } from '../api/client'
import { confirmDialog, toast } from '../ui'
import MenuButton, { type MenuItem } from '../components/MenuButton.vue'
import { projectStage, STAGES, type Stage } from '../projectStage'

const router = useRouter()
const route = useRoute()
const projects = ref<ProjectListItem[]>([])
const groups = ref<Group[]>([])
const suggestions = ref<GroupSuggestion[]>([])
const voices = ref<Voice[]>([])
const mcp = ref<McpSettings | null>(null)
const loaded = ref(false)
const error = ref('')
const title = ref('')
const creating = ref(false)
const search = ref('')
const stage = ref<Stage | 'all'>('all')

// ---- 项目（文稿分组）：当前选中的项目记在地址里，从文稿页返回时还在这个项目 ----
type GroupKey = number | 'all' | 'none'
const group = computed<GroupKey>(() => {
  const g = route.query.group
  if (g === 'none') return 'none'
  const n = Number(g)
  return g && Number.isInteger(n) && groups.value.some((x) => x.id === n) ? n : 'all'
})
function selectGroup(g: GroupKey) {
  stage.value = 'all'
  selected.value = new Set()
  void router.replace({ query: g === 'all' ? {} : { group: String(g) } })
}
const currentGroup = computed(() => (typeof group.value === 'number' ? groups.value.find((g) => g.id === group.value) ?? null : null))
const groupName = (id: number | null | undefined) => (id ? groups.value.find((g) => g.id === id)?.name ?? '' : '')
const ungroupedCount = computed(() => projects.value.filter((p) => !p.group_id).length)
const inGroup = computed(() =>
  projects.value.filter((p) => group.value === 'all' || (group.value === 'none' ? !p.group_id : p.group_id === group.value)),
)

const stageCounts = computed(() => {
  const counts = new Map<Stage, number>()
  for (const p of inGroup.value) counts.set(projectStage(p).stage, (counts.get(projectStage(p).stage) ?? 0) + 1)
  return counts
})
const stageChips = computed(() => STAGES.filter((s) => stageCounts.value.get(s.key)))

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return inGroup.value.filter(
    (p) =>
      (!q || p.title.toLowerCase().includes(q) || groupName(p.group_id).toLowerCase().includes(q)) &&
      (stage.value === 'all' || projectStage(p).stage === stage.value),
  )
})

// 新建项目、改名：就地输入
const naming = ref<{ id: number | null; name: string } | null>(null)
const nameInput = ref<HTMLInputElement | null>(null)
async function startNaming(g: Group | null) {
  naming.value = { id: g?.id ?? null, name: g?.name ?? '' }
  await nextTick()
  nameInput.value?.focus()
}
async function saveName() {
  const n = naming.value
  if (!n) return
  const name = n.name.trim()
  naming.value = null
  if (!name || (n.id && name === groupName(n.id))) return
  try {
    if (n.id) {
      await api.groups.rename(n.id, name)
    } else {
      const g = await api.groups.create(name)
      await refreshGroups()
      selectGroup(g.id)
      toast(`已新建项目「${g.name}」，在上方输入标题就会建在这个项目里`)
      return
    }
    await refreshGroups()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

async function removeGroup(g: Group) {
  const ok = await confirmDialog({
    title: `删除项目「${g.name}」？`,
    message: `只删除项目本身，里面的 ${g.project_count} 篇文稿会保留，变为未分组。`,
    confirmText: '删除项目',
    danger: true,
  })
  if (!ok) return
  try {
    await api.groups.remove(g.id)
    selectGroup('all')
    await load()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

// 移动：单篇从菜单移，多篇勾选后一起移
const selecting = ref(false)
const selected = ref(new Set<number>())
function toggleSelect(id: number) {
  const s = new Set(selected.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  selected.value = s
}
const allSelected = computed(() => filtered.value.length > 0 && filtered.value.every((p) => selected.value.has(p.id)))
function toggleAll() {
  selected.value = allSelected.value ? new Set() : new Set(filtered.value.map((p) => p.id))
}
function endSelecting() {
  selecting.value = false
  selected.value = new Set()
}

async function moveTo(ids: number[], target: number | null) {
  if (!ids.length) return
  try {
    groups.value = await api.projects.move(ids, target)
    for (const p of projects.value) if (ids.includes(p.id)) p.group_id = target
    suggestions.value = await api.groups.suggestions().catch(() => suggestions.value)
    toast(target ? `已把 ${ids.length} 篇移到「${groupName(target)}」` : `已把 ${ids.length} 篇移出项目`)
    endSelecting()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}
async function onBulkMove(e: Event) {
  const el = e.target as HTMLSelectElement
  const v = el.value
  el.value = ''
  if (v) await moveTo([...selected.value], v === 'none' ? null : Number(v))
}

function itemMenu(p: ProjectListItem): MenuItem[] {
  const moves: MenuItem[] = groups.value
    .filter((g) => g.id !== p.group_id)
    .slice(0, 8)
    .map((g) => ({ label: `移到「${g.name}」`, run: () => void moveTo([p.id], g.id) }))
  if (p.group_id) moves.push({ label: '移出项目', run: () => void moveTo([p.id], null) })
  if (groups.value.length > 8) moves.push({ label: '移到其他项目…（勾选后批量移动）', run: () => { selecting.value = true; selected.value = new Set([p.id]) } })
  return [...moves, { label: '删除文稿…', danger: true, run: () => remove(p) }]
}

// 按标题前缀整理：「金丝猴乐乐·试配·果果」这类未分组文稿 → 项目「金丝猴乐乐」
const DISMISS_KEY = 'dubdesk.groupSuggestions.dismissed'
const dismissed = ref<string>((() => { try { return localStorage.getItem(DISMISS_KEY) ?? '' } catch { return '' } })())
const suggestionKey = computed(() => suggestions.value.map((s) => `${s.name}:${s.project_ids.length}`).join('|'))
const showSuggestions = computed(() => suggestions.value.length > 0 && dismissed.value !== suggestionKey.value)
const organizing = ref(false)
function dismissSuggestions() {
  dismissed.value = suggestionKey.value
  try { localStorage.setItem(DISMISS_KEY, suggestionKey.value) } catch { /* 隐私模式下存不了也没关系 */ }
}
async function applySuggestions() {
  organizing.value = true
  try {
    let n = 0
    for (const s of suggestions.value) {
      const id = s.group_id ?? (await api.groups.create(s.name)).id
      await api.projects.move(s.project_ids, id)
      n += s.project_ids.length
    }
    toast(`已把 ${n} 篇文稿整理到 ${suggestions.value.length} 个项目`)
    await load()
  } catch (e) {
    toast(errorMessage(e), 'error')
    await load()
  } finally {
    organizing.value = false
  }
}

async function refreshGroups() {
  ;[groups.value, suggestions.value] = await Promise.all([api.groups.list(), api.groups.suggestions()])
}
watch(group, () => (search.value = ''))

// 新手引导：三步各自是否完成
const steps = computed(() => [
  { done: voices.value.some((v) => v.references.length), title: '建一个音色', text: '上传说话人 8–15 秒的参考录音并填写逐字稿。', to: '/voices', action: '去上传' },
  { done: projects.value.length > 0, title: '新建文稿', text: '粘贴文稿，一键预处理成带语气、停顿的片段。', to: '', action: '' },
  { done: !!mcp.value?.recent_calls.length, title: '接入 AI 助手（可选）', text: '在 Claude、Codex、opencode 的对话里直接处理文稿。', to: '/settings?tab=ai', action: '去配置' },
])
const showGuide = computed(() => loaded.value && steps.value.some((s, i) => !s.done && i < 2))

async function load() {
  try {
    ;[projects.value, voices.value] = await Promise.all([api.projects.list(), api.voices.list(), refreshGroups()])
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
      group_id: currentGroup.value?.id ?? null,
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
    <router-link :to="{ name: 'groups' }" class="back small">← 全部项目</router-link>
    <header class="page-head">
      <div>
        <h1>全部文稿</h1>
        <p class="lead">所有项目的文稿都在这里，适合跨项目查找、批量移动。平时进入某个项目工作会更专注。</p>
      </div>
    </header>

    <form class="create" @submit.prevent="create">
      <input
        v-model="title"
        :placeholder="currentGroup ? `在「${currentGroup.name}」里新建文稿，例如：第 2 集` : '新文稿标题，例如：产品介绍 第 1 集'"
        aria-label="新文稿标题"
      />
      <button class="btn primary" :disabled="creating || !title.trim()">{{ creating ? '创建中…' : '新建文稿' }}</button>
    </form>

    <div v-if="error" class="error">{{ error }}</div>

    <section v-if="loaded && showSuggestions" class="suggest row small" aria-label="整理建议">
      <span>
        可以按标题把 {{ suggestions.reduce((n, s) => n + s.project_ids.length, 0) }} 篇未分组的文稿整理成项目：
        <template v-for="(s, i) in suggestions.slice(0, 4)" :key="s.name"><template v-if="i">、</template>「{{ s.name }}」{{ s.project_ids.length }} 篇<template v-if="s.group_id">（归入已有项目）</template></template><template v-if="suggestions.length > 4"> 等 {{ suggestions.length }} 个</template>
      </span>
      <div class="spacer" />
      <button type="button" class="btn small primary" :disabled="organizing" @click="applySuggestions">{{ organizing ? '整理中…' : '一键整理' }}</button>
      <button type="button" class="btn small link" @click="dismissSuggestions">不用了</button>
    </section>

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
      <nav class="groups row" aria-label="按项目查看">
        <button type="button" class="group-chip" :class="{ on: group === 'all' }" :aria-pressed="group === 'all'" @click="selectGroup('all')">全部 <span>{{ projects.length }}</span></button>
        <button
          v-for="g in groups"
          :key="g.id"
          type="button"
          class="group-chip"
          :class="{ on: group === g.id }"
          :aria-pressed="group === g.id"
          @click="selectGroup(g.id)"
        >{{ g.name }} <span>{{ g.project_count }}</span></button>
        <button
          v-if="groups.length && ungroupedCount"
          type="button"
          class="group-chip"
          :class="{ on: group === 'none' }"
          :aria-pressed="group === 'none'"
          @click="selectGroup('none')"
        >未分组 <span>{{ ungroupedCount }}</span></button>
        <input
          v-if="naming && naming.id === null"
          ref="nameInput"
          v-model="naming.name"
          class="name-input"
          maxlength="100"
          placeholder="项目名，回车保存"
          aria-label="新项目名"
          @keyup.enter="saveName"
          @keyup.esc="naming = null"
          @blur="saveName"
        />
        <button v-else type="button" class="btn small link" @click="startNaming(null)">+ 新建项目</button>
      </nav>

      <div v-if="currentGroup" class="group-head row">
        <input
          v-if="naming && naming.id === currentGroup.id"
          ref="nameInput"
          v-model="naming.name"
          class="name-input big"
          maxlength="100"
          aria-label="项目名"
          @keyup.enter="saveName"
          @keyup.esc="naming = null"
          @blur="saveName"
        />
        <h2 v-else>{{ currentGroup.name }}</h2>
        <router-link :to="{ name: 'group', params: { id: currentGroup.id } }" class="small">打开项目 →</router-link>
        <MenuButton
          class="ghost more"
          :aria-label="`项目「${currentGroup.name}」的更多操作`"
          align="left"
          :items="[
            { label: '重命名', run: () => startNaming(currentGroup) },
            { label: '删除项目…', danger: true, run: () => removeGroup(currentGroup!) },
          ]"
        />
      </div>

      <div v-if="selecting" class="bulk row small" role="toolbar" aria-label="批量操作">
        <label class="row check-all"><input type="checkbox" :checked="allSelected" @change="toggleAll" /> 全选</label>
        <span class="muted">已选 {{ selected.size }} 篇</span>
        <select :disabled="!selected.size" aria-label="把选中的文稿移到项目" @change="onBulkMove">
          <option value="">移到项目…</option>
          <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
          <option value="none">移出项目（未分组）</option>
        </select>
        <span v-if="!groups.length" class="faint">还没有项目，先点上方「+ 新建项目」</span>
        <div class="spacer" />
        <button type="button" class="btn small link" @click="endSelecting">完成</button>
      </div>

      <div class="list-head row">
        <span class="muted small">{{ inGroup.length }} 篇</span>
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
        <button v-if="!selecting && inGroup.length" type="button" class="btn small link" title="勾选多篇，一起移到项目" @click="selecting = true">选择</button>
        <input v-if="projects.length > 6" v-model="search" class="search" :placeholder="group === 'all' ? '搜索标题或项目' : '搜索标题'" aria-label="搜索文稿" />
      </div>
      <ul class="list">
        <li v-for="p in filtered" :key="p.id" :class="{ selecting, picked: selected.has(p.id) }">
          <input v-if="selecting" :id="`pick-${p.id}`" type="checkbox" class="pick" :checked="selected.has(p.id)" @change="toggleSelect(p.id)" />
          <!-- 选择模式下整行是勾选框的标签：点哪里都是勾选，不会打开文稿 -->
          <component
            :is="selecting ? 'label' : RouterLink"
            v-bind="selecting ? { for: `pick-${p.id}` } : { to: { name: 'project', params: { id: p.id } } }"
            class="item"
          >
            <div class="main">
              <div class="t">{{ p.title }}<span v-if="p.kind === 'drama'" class="badge plain kind">情景剧</span></div>
              <div class="faint small">
                <template v-if="group === 'all' && p.group_id">{{ groupName(p.group_id) }} · </template>{{ voiceName(p.voice_id ?? null) }} · {{ fmt(p.updated_at) }}
              </div>
            </div>
            <div class="prog">
              <span class="small stage" :class="`st-${projectStage(p).stage}`">{{ projectStage(p).text }}</span>
              <div v-if="p.segment_count" class="progress"><div :style="{ width: pct(p) + '%' }" /></div>
            </div>
          </component>
          <MenuButton
            class="ghost more"
            :aria-label="`${p.title} 的更多操作`"
            :items="itemMenu(p)"
          />
        </li>
        <li v-if="!filtered.length" class="empty small">{{ !inGroup.length && currentGroup ? '这个项目里还没有文稿：在上方输入标题新建，或在「全部」里勾选文稿移进来' : '没有符合条件的文稿' }}</li>
      </ul>
    </template>
    <div v-else-if="!showGuide" class="empty">
      <h2>还没有文稿</h2>
      <p>在上方输入标题，新建第一篇。</p>
    </div>
  </div>
</template>

<style scoped>
.back { color: var(--muted); display: inline-block; margin-bottom: 10px; }
.create { display: flex; gap: 10px; margin: 28px 0 32px; }
.create input { flex: 1; padding: 10px 14px; font-size: 15px; }
.guide { border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); padding: 20px 0 24px; margin-bottom: 32px; }
.guide ol { list-style: none; padding: 0; margin: 14px 0 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 24px; }
.guide li { display: flex; gap: 12px; }
.guide li.done { opacity: 0.55; }
.num { flex: none; width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--border-strong); display: grid; place-items: center; font-family: var(--font-serif); font-size: 14px; }
.guide li.done .num { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.st-title { font-family: var(--font-serif); font-size: 16px; margin-bottom: 2px; }
.list-head { margin-bottom: 6px; gap: 8px; }
.suggest { gap: 8px; padding: 10px 14px; margin: -12px 0 24px; background: var(--surface-2); border-radius: var(--radius-s); line-height: 1.6; }
.groups { gap: 6px; flex-wrap: wrap; margin-bottom: 18px; }
.group-chip { border: 1px solid var(--border); background: none; color: var(--text); border-radius: 999px; padding: 3px 12px; font: inherit; font-size: 13.5px; cursor: pointer; max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.group-chip span { color: var(--faint); font-variant-numeric: tabular-nums; margin-left: 2px; }
.group-chip:hover { border-color: var(--border-strong); }
.group-chip.on { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.group-chip.on span { color: inherit; opacity: 0.7; }
.name-input { width: 180px; padding: 3px 10px; font-size: 13.5px; }
.name-input.big { width: min(360px, 100%); font-family: var(--font-serif); font-size: 20px; padding: 2px 8px; }
.group-head { gap: 6px; margin-bottom: 12px; }
.group-head h2 { font-family: var(--font-serif); font-size: 22px; font-weight: 400; margin: 0; }
.group-head .more { opacity: 0.7; }
.bulk { gap: 10px; padding: 8px 12px; margin-bottom: 10px; background: var(--surface-2); border-radius: var(--radius-s); flex-wrap: wrap; }
.check-all { gap: 6px; }
.list li.selecting .item { padding-left: 40px; cursor: pointer; }
.list li.picked { background: var(--surface-2); }
.pick { position: absolute; left: 12px; top: 50%; transform: translateY(-50%); z-index: 1; }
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
.stage.st-generate { color: var(--warn); }
.stage.st-listen { color: var(--accent); }
.stage.st-exported { color: var(--ok); }
@media (max-width: 760px) {
  .create { flex-direction: column; }
  .item { flex-direction: column; align-items: flex-start; gap: 8px; padding-right: 64px; }
  .prog { width: 100%; align-items: flex-start; }
  .more { opacity: 0.85; }
}
.kind { margin-left: 8px; vertical-align: 2px; font-size: 11.5px; }
</style>
