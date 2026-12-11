<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { usePolling } from '../composables'
import { useRouter } from 'vue-router'
import { api, errorMessage, type Engine, type GroupDetail, type GroupPatch, type ProjectListItem, type Role, type Voice } from '../api/client'
import { confirmDialog, toast } from '../ui'
import MenuButton, { type MenuItem } from '../components/MenuButton.vue'
import GroupDictionary from '../components/GroupDictionary.vue'
import RolePanel from '../components/RolePanel.vue'
import { nextStep, projectStage } from '../projectStage'
import { fmtDuration, fmtWhen, moveItem } from '../groupView'

/** 项目工作台：只看这个项目的文稿，按项目里的顺序排，带汇总进度和项目默认设置。 */
const props = defineProps<{ id: number }>()
const router = useRouter()

const group = ref<GroupDetail | null>(null)
const others = ref<ProjectListItem[]>([]) // 不在本项目里的文稿：用来「移进已有文稿」
const voices = ref<Voice[]>([])
const engines = ref<Engine[]>([])
const error = ref('')
const title = ref('')
const creating = ref(false)

const docs = computed(() => group.value?.projects ?? [])
const next = computed(() => nextStep(docs.value))
const pct = computed(() => (group.value?.segment_count ? Math.round(((group.value.done_count ?? 0) / group.value.segment_count) * 100) : 0))
const voiceName = (id: number | null | undefined) => voices.value.find((v) => v.id === id)?.name ?? '未选择音色'
const busy = computed(() => new Set(group.value?.busy_project_ids ?? []))
// 情景剧的角色：项目里有情景剧、默认类型是情景剧或已经有角色时显示角色面板
const roles = ref<Role[]>([])
const showRoles = computed(() =>
  roles.value.length > 0 || group.value?.default_kind === 'drama' || docs.value.some((p) => p.kind === 'drama'),
)
async function loadRoles() {
  try {
    roles.value = await api.groups.roles(props.id)
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

async function load() {
  try {
    const [g, all, v, e, r] = await Promise.all([
      api.groups.get(props.id), api.projects.list(), api.voices.list(), api.engines(), api.groups.roles(props.id),
    ])
    roles.value = r
    group.value = g
    others.value = all.filter((p) => p.group_id !== props.id)
    voices.value = v
    engines.value = e
    if (busy.value.size) poll.start()
  } catch (e) {
    error.value = errorMessage(e)
  }
}
async function refresh() {
  try {
    group.value = await api.groups.get(props.id)
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

// ---- 一键生成、整体导出 ----
// 待生成的段数：没生成的 + 改过待重新生成的（不含没分段的文稿）
const todoCount = computed(() =>
  docs.value.reduce((n, p) => n + (p.segment_count ?? 0) - (p.done_count ?? 0) + (p.stale_count ?? 0), 0),
)
const unfinished = computed(() => docs.value.filter((p) => !p.segment_count || (p.done_count ?? 0) < (p.segment_count ?? 0)))
const generating = ref(false)
const exporting = ref(false)
const poll = usePolling(async () => {
  await refresh()
  if (!busy.value.size) {
    poll.stop()
    toast(group.value?.listen_count ? `生成完了，有 ${group.value.listen_count} 段待试听` : '本项目的生成任务都完成了')
  }
}, 1500, { pauseWhenHidden: false })

async function generateAll() {
  generating.value = true
  try {
    const r = await api.groups.generate(props.id)
    const skipped = r.skipped ?? []
    const jobs = r.jobs ?? []
    if (jobs.length) {
      const segs = jobs.reduce((n, j) => n + j.total, 0)
      toast(`已开始生成 ${jobs.length} 篇共 ${segs} 段${skipped.length ? `，跳过 ${skipped.length} 篇` : ''}`)
    }
    if (skipped.length) {
      toast(skipped.map((s) => `「${s.title}」：${s.reason}`).join('；'), jobs.length ? 'ok' : 'error', { ms: 8000 })
    } else if (!jobs.length) {
      toast('没有需要生成的片段')
    }
    await refresh()
    if (busy.value.size) poll.start()
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    generating.value = false
  }
}

async function exportAll(gapMs = 1000) {
  const g = group.value
  if (!g) return
  if (g.stale_count) {
    const ok = await confirmDialog({
      title: `有 ${g.stale_count} 段改过还没重新生成`,
      message: '这些片段导出的会是修改之前的旧音频。建议先点「生成全部」更新后再导出。',
      confirmText: '仍然导出旧音频',
    })
    if (!ok) return
  }
  exporting.value = true
  try {
    await api.groups.export(g.id, g.name, gapMs)
    toast('项目交付包已开始下载')
    await refresh()
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    exporting.value = false
  }
}

// ---- 项目名、简介 ----
const renaming = ref(false)
const nameDraft = ref('')
const nameInput = ref<HTMLInputElement | null>(null)
async function startRename() {
  if (!group.value) return
  nameDraft.value = group.value.name
  renaming.value = true
  await nextTick()
  nameInput.value?.select()
}
async function saveName() {
  const name = nameDraft.value.trim()
  renaming.value = false
  if (!group.value || !name || name === group.value.name) return
  await patch({ name })
}
const descDraft = ref<string | null>(null) // 正在编辑时为草稿
async function saveDesc() {
  if (descDraft.value === null || !group.value) return
  const d = descDraft.value.trim()
  descDraft.value = null
  if (d !== (group.value.description ?? '')) await patch({ description: d })
}
async function patch(body: GroupPatch) {
  if (!group.value) return
  try {
    const g = await api.groups.update(props.id, body)
    group.value = { ...group.value, ...g, projects: group.value.projects }
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

async function removeGroup() {
  const g = group.value
  if (!g) return
  const ok = await confirmDialog({
    title: `删除项目「${g.name}」？`,
    message: `只删除项目本身，里面的 ${g.project_count} 篇文稿会保留，变为未归项目。`,
    confirmText: '删除项目',
    danger: true,
  })
  if (!ok) return
  try {
    await api.groups.remove(g.id)
    toast(`已删除项目「${g.name}」`)
    router.push({ name: 'groups' })
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

// ---- 新建、移进、移出、删除文稿 ----
async function create() {
  const t = title.value.trim()
  if (!t) return
  creating.value = true
  try {
    // 只传标题和项目：音色、类型、引擎、领域用项目的默认设置
    const p = await api.projects.create({ title: t, group_id: props.id })
    router.push({ name: 'project', params: { id: p.id } })
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    creating.value = false
  }
}

async function moveIn(e: Event) {
  const el = e.target as HTMLSelectElement
  const id = Number(el.value)
  el.value = ''
  if (!id) return
  try {
    await api.projects.move([id], props.id)
    others.value = others.value.filter((p) => p.id !== id)
    await refresh()
  } catch (err) {
    toast(errorMessage(err), 'error')
  }
}

async function moveOut(p: ProjectListItem) {
  try {
    await api.projects.move([p.id], null)
    others.value = [p, ...others.value]
    await refresh()
    toast(`已把「${p.title}」移出项目`)
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

async function removeDoc(p: ProjectListItem) {
  const ok = await confirmDialog({ title: `删除「${p.title}」？`, message: '文稿、片段和全部生成的音频都会删除，无法撤销。', confirmText: '删除', danger: true })
  if (!ok) return
  try {
    await api.projects.remove(p.id)
    toast('已删除')
    await refresh()
  } catch (e) {
    toast(errorMessage(e), 'error')
  }
}

// ---- 排序：拖动或菜单里上移、下移 ----
async function reorder(from: number, to: number) {
  if (!group.value) return
  const cur = group.value.projects ?? []
  const list = moveItem(cur, from, to)
  if (list === cur) return
  group.value = { ...group.value, projects: list } // 先显示新顺序
  try {
    group.value = await api.groups.reorder(props.id, list.map((p) => p.id))
  } catch (e) {
    toast(errorMessage(e), 'error')
    await refresh()
  }
}
const dragFrom = ref<number | null>(null)
const dragOver = ref<number | null>(null)
function onDragStart(i: number, e: DragEvent) {
  dragFrom.value = i
  e.dataTransfer?.setData('text/plain', String(i))
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}
function onDrop(i: number) {
  const from = dragFrom.value
  dragFrom.value = dragOver.value = null
  if (from !== null) void reorder(from, i)
}
function onDragEnd() {
  dragFrom.value = dragOver.value = null
}

function itemMenu(p: ProjectListItem, i: number): MenuItem[] {
  return [
    { label: '上移', disabled: i === 0, run: () => void reorder(i, i - 1) },
    { label: '下移', disabled: i === docs.value.length - 1, run: () => void reorder(i, i + 1) },
    { label: '移出项目', run: () => void moveOut(p) },
    { label: '删除文稿…', danger: true, run: () => void removeDoc(p) },
  ]
}

// ---- 默认设置 ----
function setDefault(key: 'default_voice_id' | 'default_engine_id' | 'default_kind' | 'default_subject', e: Event) {
  const v = (e.target as HTMLSelectElement).value
  const value = key === 'default_voice_id' ? Number(v) || null : v || null
  void patch({ [key]: value } as GroupPatch).then(() => toast('已保存：之后在本项目里新建的文稿会用这个设置'))
}

onMounted(load)
</script>

<template>
  <div class="page">
    <router-link :to="{ name: 'groups' }" class="back small">← 全部项目</router-link>
    <div v-if="error" class="error">{{ error }}</div>

    <template v-if="group">
      <header class="head">
        <div class="row title-row">
          <input
            v-if="renaming"
            ref="nameInput"
            v-model="nameDraft"
            class="name-input"
            maxlength="100"
            aria-label="项目名"
            @keyup.enter="saveName"
            @keyup.esc="renaming = false"
            @blur="saveName"
          />
          <h1 v-else class="name" title="点击改名" @click="startRename">{{ group.name }}</h1>
          <MenuButton
            class="ghost more"
            :aria-label="`项目「${group.name}」的更多操作`"
            align="left"
            :items="[
              { label: '重命名', run: () => void startRename() },
              { label: '删除项目…', danger: true, run: () => void removeGroup() },
            ]"
          />
        </div>
        <textarea
          v-if="descDraft !== null"
          v-model="descDraft"
          class="desc-input"
          rows="2"
          maxlength="2000"
          placeholder="一句话说明这个项目：给谁看、什么风格（选填）"
          aria-label="项目简介"
          @blur="saveDesc"
          @keydown.esc="descDraft = null"
        />
        <p v-else class="desc" :class="{ placeholder: !group.description }" @click="descDraft = group.description ?? ''">
          {{ group.description || '添加项目简介…' }}
        </p>
      </header>

      <section class="summary" aria-label="项目进度">
        <div class="stats">
          <div><b>{{ group.project_count }}</b><span>篇文稿</span></div>
          <div><b>{{ group.done_count }}<small>/{{ group.segment_count }}</small></b><span>段已生成</span></div>
          <div><b>{{ fmtDuration(group.duration) || '—' }}</b><span>已生成时长</span></div>
          <div v-if="group.stale_count"><b class="warnc">{{ group.stale_count }}</b><span>段待重新生成</span></div>
          <div v-if="group.listen_count"><b class="accentc">{{ group.listen_count }}</b><span>段待试听</span></div>
        </div>
        <div class="progress"><div :style="{ width: pct + '%' }" /></div>
        <div class="actions row">
          <button
            type="button"
            class="btn small"
            :class="{ primary: todoCount > 0 }"
            :disabled="generating || busy.size > 0 || todoCount === 0"
            :title="todoCount ? '按项目里的顺序，每篇只生成还没生成和改过的片段' : '没有需要生成的片段'"
            @click="generateAll"
          >{{ busy.size ? `生成中（${busy.size} 篇）…` : generating ? '提交中…' : todoCount ? `生成全部（${todoCount} 段）` : '都已生成' }}</button>
          <button
            type="button"
            class="btn small"
            :class="{ primary: todoCount === 0 && !unfinished.length }"
            :disabled="exporting || busy.size > 0 || !docs.length || unfinished.length > 0"
            :title="unfinished.length ? `还有 ${unfinished.length} 篇没全部生成：${unfinished.slice(0, 5).map((p) => p.title).join('、')}` : '每篇一个交付包目录，外加整片音频、整片字幕和 project.json；整片里篇与篇之间空 1 秒'"
            @click="exportAll()"
          >{{ exporting ? '打包中…' : '导出项目交付包' }}</button>
          <MenuButton
            class="btn small ghost"
            aria-label="导出项目交付包的其他选项"
            :disabled="exporting || busy.size > 0 || !docs.length || unfinished.length > 0"
            :items="[
              { label: '整片篇与篇之间不留空白', run: () => void exportAll(0) },
              { label: '整片篇与篇之间空 2 秒', run: () => void exportAll(2000) },
            ]"
          />
          <span v-if="unfinished.length && docs.length" class="faint small">全部生成后才能导出项目交付包</span>
        </div>
        <p v-if="next" class="next small">
          下一步：<router-link :to="{ name: 'project', params: { id: next.doc.id } }">{{ next.doc.title }}</router-link>
          <span class="muted"> · {{ next.text }}</span>
        </p>
        <p v-else-if="docs.length" class="next small ok">本项目的文稿都已生成并听过，可以导出项目交付包。</p>
      </section>

      <div class="layout">
        <div class="main">
          <form class="create" @submit.prevent="create">
            <input v-model="title" maxlength="200" :placeholder="`新建第 ${docs.length + 1} 篇，例如：${docs.length ? '第 ' + (docs.length + 1) + ' 集' : '片头'}`" aria-label="新文稿标题" />
            <button class="btn primary" :disabled="creating || !title.trim()">{{ creating ? '创建中…' : '新建文稿' }}</button>
          </form>

          <ol v-if="docs.length" class="list">
            <li
              v-for="(p, i) in docs"
              :key="p.id"
              :class="{ dragging: dragFrom === i, over: dragOver === i && dragFrom !== i }"
              draggable="true"
              @dragstart="onDragStart(i, $event)"
              @dragover.prevent="dragOver = i"
              @dragleave="dragOver === i && (dragOver = null)"
              @drop.prevent="onDrop(i)"
              @dragend="onDragEnd"
            >
              <span class="handle" title="拖动调整顺序" aria-hidden="true">⋮⋮</span>
              <router-link :to="{ name: 'project', params: { id: p.id } }" class="item" draggable="false">
                <span class="idx">{{ i + 1 }}</span>
                <div class="body">
                  <div class="t">{{ p.title }}<span v-if="p.kind === 'drama'" class="badge plain kind">情景剧</span></div>
                  <div class="faint small">
                    {{ voiceName(p.voice_id) }}<template v-if="fmtDuration(p.duration)"> · {{ fmtDuration(p.duration) }}</template> · {{ fmtWhen(p.updated_at) }}
                  </div>
                </div>
                <div class="prog">
                  <span v-if="busy.has(p.id)" class="small stage st-listen">生成中…</span>
                  <span v-else class="small stage" :class="`st-${projectStage(p).stage}`">{{ projectStage(p).text }}</span>
                  <div v-if="p.segment_count" class="progress"><div :style="{ width: Math.round(((p.done_count ?? 0) / p.segment_count) * 100) + '%' }" /></div>
                </div>
              </router-link>
              <MenuButton class="ghost more" :aria-label="`${p.title} 的更多操作`" :items="itemMenu(p, i)" />
            </li>
          </ol>
          <div v-else class="empty small">这个项目里还没有文稿：在上方输入标题新建，或从右侧把已有文稿移进来。</div>

          <RolePanel
            v-if="showRoles"
            class="block"
            :group-id="group.id"
            :roles="roles"
            :voices="voices"
            :in-group="true"
            :narrator-voice-id="null"
            :has-narrator="false"
            @changed="loadRoles(); refresh()"
            @error="(m: string) => toast(m, 'error')"
          />
          <GroupDictionary class="block" :group-id="group.id" @applied="refresh" />
        </div>

        <aside class="side">
          <section>
            <h2 class="eyebrow">项目默认设置</h2>
            <p class="faint small hint">在本项目里新建文稿时使用；已建的文稿不变，各篇仍可单独改。</p>
            <label class="field">类型
              <select :value="group.default_kind ?? ''" @change="setDefault('default_kind', $event)">
                <option value="">（不设默认：讲课）</option>
                <option value="lecture">讲课（单人）</option>
                <option value="drama">情景剧（多角色）</option>
              </select>
            </label>
            <label class="field">音色
              <select :value="group.default_voice_id ?? ''" @change="setDefault('default_voice_id', $event)">
                <option value="">（不设默认）</option>
                <option v-for="v in voices" :key="v.id" :value="v.id">{{ v.name }}</option>
              </select>
            </label>
            <label class="field">引擎
              <select :value="group.default_engine_id ?? ''" @change="setDefault('default_engine_id', $event)">
                <option value="">（不设默认：系统默认引擎）</option>
                <option v-for="e in engines" :key="e.id" :value="e.id" :disabled="!e.available">{{ e.name }}{{ e.available ? '' : '（不可用）' }}</option>
              </select>
            </label>
            <label class="field">内容领域
              <select :value="group.default_subject ?? ''" @change="setDefault('default_subject', $event)">
                <option value="">（不设默认：通用）</option>
                <option value="general">通用</option>
                <option value="math">数学</option>
                <option value="electrical">电学</option>
              </select>
            </label>
          </section>
          <section v-if="others.length">
            <h2 class="eyebrow">移进已有文稿</h2>
            <select aria-label="把已有文稿移进本项目" @change="moveIn">
              <option value="">选择一篇文稿…</option>
              <option v-for="p in others" :key="p.id" :value="p.id">{{ p.title }}</option>
            </select>
          </section>
        </aside>
      </div>
    </template>
    <div v-else-if="!error" class="skeleton" style="height: 240px; margin-top: 24px" />
  </div>
</template>

<style scoped>
.back { color: var(--muted); }
.head { margin: 10px 0 24px; }
.title-row { gap: 6px; flex-wrap: nowrap; }
.name { font-family: var(--font-serif); font-weight: 400; font-size: 34px; line-height: 1.25; margin: 0; cursor: text; overflow-wrap: anywhere; }
.name-input { flex: 1; font-family: var(--font-serif); font-size: 30px; padding: 2px 8px; }
.more { opacity: 0.7; font-size: 16px; line-height: 1; padding: 4px 10px; }
.desc { margin: 8px 0 0; color: var(--muted); line-height: 1.7; max-width: 680px; cursor: text; white-space: pre-wrap; }
.desc.placeholder { color: var(--faint); }
.desc-input { width: 100%; max-width: 680px; margin-top: 8px; resize: vertical; }
.summary { border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); padding: 18px 0; margin-bottom: 28px; display: flex; flex-direction: column; gap: 12px; }
.stats { display: flex; gap: 36px; flex-wrap: wrap; }
.stats div { display: flex; flex-direction: column; gap: 2px; }
.stats b { font-family: var(--font-serif); font-weight: 400; font-size: 26px; line-height: 1.2; font-variant-numeric: tabular-nums; }
.stats b small { font-size: 15px; color: var(--faint); }
.stats span { font-size: 12.5px; color: var(--muted); }
.warnc { color: var(--warn); }
.accentc { color: var(--accent); }
.actions { gap: 6px; }
.block { margin-top: 36px; }
.next { margin: 0; }
.next.ok { color: var(--ok); }
.layout { display: grid; grid-template-columns: minmax(0, 1fr) 240px; gap: 40px; align-items: start; }
.create { display: flex; gap: 10px; margin-bottom: 20px; }
.create input { flex: 1; padding: 10px 14px; font-size: 15px; }
.list { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--border); }
.list li { position: relative; border-bottom: 1px solid var(--border); transition: background 0.15s; }
.list li.dragging { opacity: 0.4; }
.list li.over { box-shadow: inset 0 2px 0 var(--accent); }
.handle { position: absolute; left: -22px; top: 50%; transform: translateY(-50%); color: var(--faint); cursor: grab; font-size: 13px; letter-spacing: -2px; opacity: 0; user-select: none; }
.list li:hover .handle { opacity: 1; }
.item { display: flex; align-items: center; gap: 16px; padding: 14px 56px 14px 4px; color: var(--text); }
.item:hover { text-decoration: none; background: var(--surface-2); }
.idx { flex: none; width: 28px; text-align: right; font-family: var(--font-serif); font-size: 18px; color: var(--faint); font-variant-numeric: tabular-nums; }
.body { flex: 1; min-width: 0; }
.t { font-family: var(--font-serif); font-size: 18px; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kind { margin-left: 8px; vertical-align: 2px; font-size: 11.5px; }
.prog { width: 150px; display: flex; flex-direction: column; gap: 6px; align-items: flex-end; }
.prog .progress { width: 100%; }
.list li > .menu-wrap { position: absolute; right: 4px; top: 50%; transform: translateY(-50%); }
.list li .more { opacity: 0.6; }
.list li:hover .more, .more:focus-visible, .more[aria-expanded='true'] { opacity: 1; }
.stage { color: var(--muted); white-space: nowrap; }
.stage.st-generate { color: var(--warn); }
.stage.st-listen { color: var(--accent); }
.stage.st-exported { color: var(--ok); }
.side { display: flex; flex-direction: column; gap: 28px; position: sticky; top: 24px; }
.side section { display: flex; flex-direction: column; gap: 12px; }
.side h2 { margin: 0; font-weight: 400; }
.hint { margin: -4px 0 0; line-height: 1.6; }
@media (max-width: 900px) {
  .layout { grid-template-columns: 1fr; }
  .side { position: static; }
  .handle { display: none; }
}
@media (max-width: 760px) {
  .create { flex-direction: column; }
  .item { flex-wrap: wrap; padding-right: 48px; }
  .prog { width: 100%; align-items: flex-start; padding-left: 44px; }
}
</style>
