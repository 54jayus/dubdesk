<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import MenuButton from '../components/MenuButton.vue'
import RolePanel from '../components/RolePanel.vue'
import SegmentCard from '../components/SegmentCard.vue'
import { api, errorMessage, needsGeneration, needsListening, STATUS_LABELS, type Engine, type ExportFormat, type Job, type Kind, type Mode, type Project, type Subject, type Segment, type Voice } from '../api/client'
import { usePolling } from '../composables'
import { busySegmentIds, isJobActive, summarizeJobs } from '../jobs'
import { buildPageRows, sectionOfSegment, type PageSection } from '../pageRows'
import { confirmDialog, toast } from '../ui'

const props = defineProps<{ id: number }>()

const project = ref<Project | null>(null)
const voices = ref<Voice[]>([])
const engines = ref<Engine[]>([])
const llmReady = ref(false)
const jobs = ref<Job[]>([]) // 正在跟踪的任务（进行中的，加上最近结束的）
const error = ref('')
const notices = ref<string[]>([])
const originalText = ref('')
const titleDraft = ref('')
const titleEl = ref<HTMLTextAreaElement | null>(null)
const useLlm = ref(true)
const showSource = ref(false)
const savingSource = ref(false)
const preprocessing = ref(false)
const preprocessStarted = ref(0)
const now = ref(Date.now())
let tick: ReturnType<typeof setInterval> | undefined
watch(preprocessing, (on) => {
  clearInterval(tick)
  if (on) {
    preprocessStarted.value = now.value = Date.now()
    tick = setInterval(() => (now.value = Date.now()), 1000)
  }
})
onBeforeUnmount(() => clearInterval(tick))
const preprocessElapsed = computed(() => {
  const s = Math.max(0, Math.round((now.value - preprocessStarted.value) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})
const restoring = ref(false)
const exporting = ref('')
const autoAdvance = ref(false)
const cardRefs = new Map<number, InstanceType<typeof SegmentCard>>()

function setCardRef(id: number, el: unknown) {
  if (el) cardRefs.set(id, el as InstanceType<typeof SegmentCard>)
  else cardRefs.delete(id)
}

const job = computed(() => summarizeJobs(jobs.value))
const jobActive = computed(() => jobs.value.some(isJobActive))
const busyIds = computed(() => busySegmentIds(jobs.value))
/** 从片段卡片上点的重新生成：任务 id → 片段 id、原来的音频。完成后展开版本并自动播放新音频 */
const followUps = new Map<number, { segId: number; prevAudioId: number | null }>()
const originalDirty = computed(() => project.value != null && originalText.value !== project.value.original_text)
const engine = computed(() => {
  const id = project.value?.engine_id
  return engines.value.find((e) => (id ? e.id === id : e.is_default)) ?? null
})
const voice = computed(() => voices.value.find((v) => v.id === project.value?.voice_id) ?? null)
const LECTURE_PLACEHOLDER = [
  '粘贴需要配音的文稿……', '', '要按课件分页，就在每页开头单独写一行页码标记，例如：', '【第 1 页】', '同学们好……',
].join('\n')
const DRAMA_PLACEHOLDER = [
  '粘贴剧本……', '', '每句台词写成「角色：台词」，名字后括号里的说明不念，会当作情绪提示：',
  '张三：你怎么才来？', '李四（小声）：路上堵车了。', '（门响）', '没有说话人的句子是旁白。',
].join('\n')
const isDrama = computed(() => project.value?.kind === 'drama')
const voiceProblem = computed(() => {
  if (!engine.value?.capabilities.requires_reference) return ''
  // 情景剧：只有旁白片段才用文稿音色；角色没选音色的提示在角色面板里
  if (isDrama.value && !segments.value.some((s) => !s.role_id)) return ''
  if (!voice.value) return isDrama.value ? '有旁白片段，请先选择旁白音色' : '当前引擎需要音色，请先选择音色'
  if (!voice.value.references.length) return `音色「${voice.value.name}」还没有参考录音，请到「音色」页面上传`
  return ''
})
const segments = computed(() => project.value?.segments ?? [])
const onlySuspicious = ref(false)
// 「只看需要试听的」也保留待重新生成的片段：刚锁了读音的片段不能一下子从眼前消失
const visibleSegments = computed(() =>
  onlySuspicious.value ? segments.value.filter((s) => needsListening(s) || s.audio_stale) : segments.value,
)
// 按页显示：原文里【第 N 页】这类标记切出的页（与交付包一致），在每页第一段前插分隔条
const sections = computed(() => project.value?.sections ?? [])
const pageOf = computed(() => sectionOfSegment(sections.value))
// 片段多时按页收起：收起的页只留标题行；工具栏有页码条，点了跳到那一页
const collapsedPages = ref(new Set<number>())
const pageRows = computed(() =>
  buildPageRows(visibleSegments.value, sections.value, segments.value, needsListening).filter(
    (r) => r.kind === 'page' || !collapsedPages.value.has(pageOf.value.get(r.segment.id)?.index ?? -1),
  ),
)
const visiblePages = computed(() => pageRows.value.filter((r) => r.kind === 'page'))
const allCollapsed = computed(() => sections.value.length > 0 && sections.value.every((s) => collapsedPages.value.has(s.index)))

function togglePage(index: number) {
  const next = new Set(collapsedPages.value)
  if (next.has(index)) next.delete(index)
  else next.add(index)
  collapsedPages.value = next
}

function toggleAllPages() {
  collapsedPages.value = allCollapsed.value ? new Set() : new Set(sections.value.map((s) => s.index))
}

async function jumpToPage(index: number) {
  if (collapsedPages.value.has(index)) togglePage(index)
  await nextTick()
  document.getElementById(`page-${index}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

/** 播放某段：所在页收起时先展开 */
async function revealSegment(seg: Segment) {
  const page = pageOf.value.get(seg.id)?.index
  if (page != null && collapsedPages.value.has(page)) {
    togglePage(page)
    await nextTick()
  }
}

async function playSegment(seg: Segment) {
  currentId.value = seg.id
  await revealSegment(seg)
  cardRefs.get(seg.id)?.playAudio()
}

// ---- 试听快捷键 ----
// 空格 播放/暂停 · 回车 标为听过并播下一段 · J / K 下一段 / 上一段 · R 重新生成
const currentId = ref<number | null>(null)
const showShortcuts = ref(false)

function playable(list: Segment[]) {
  return list.filter((s) => !!s.current_audio_id)
}

/** 当前段；还没有时取第一段需要试听的，没有就取第一段有音频的 */
function currentOrFirst(): Segment | undefined {
  const list = playable(visibleSegments.value)
  return list.find((s) => s.id === currentId.value) ?? list.find(needsListening) ?? list[0]
}

function neighbour(step: 1 | -1): Segment | undefined {
  const list = playable(visibleSegments.value)
  const i = list.findIndex((s) => s.id === currentId.value)
  if (i < 0) return currentOrFirst()
  return list[i + step]
}

function isTyping(el: EventTarget | null) {
  const t = el as HTMLElement | null
  return !!t && (['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName) || t.isContentEditable)
}

async function onShortcut(e: KeyboardEvent) {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || isTyping(e.target)) return
  if (document.querySelector('[role="dialog"], [role="alertdialog"]')) return
  const onButton = (e.target as HTMLElement | null)?.closest('button, a, summary')
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
  if (key === '?') {
    showShortcuts.value = !showShortcuts.value
    return
  }
  if ((key === ' ' || key === 'Enter') && onButton) return // 焦点在按钮上时保持按钮自己的行为
  if (!['j', 'k', 'r', ' ', 'Enter'].includes(key)) return
  e.preventDefault()
  if (key === ' ') {
    const seg = currentOrFirst()
    if (!seg) return
    if (seg.id !== currentId.value) return void playSegment(seg)
    await revealSegment(seg)
    cardRefs.get(seg.id)?.togglePlay()
  } else if (key === 'Enter') {
    const seg = currentOrFirst()
    if (!seg) return
    if (seg.id !== currentId.value) return void playSegment(seg)
    // 先找好下一段：「只看需要试听的」时标完这一段就会从列表里消失
    const next = neighbour(1)
    const marked = await cardRefs.get(seg.id)?.markHeard()
    if (next) void playSegment(next)
    else if (marked) toast(listenCount.value ? `已到最后一段，还剩 ${listenCount.value} 段待试听` : '都听完了', 'ok')
  } else if (key === 'j' || key === 'k') {
    const seg = neighbour(key === 'j' ? 1 : -1)
    if (seg) void playSegment(seg)
  } else if (key === 'r') {
    const seg = segments.value.find((s) => s.id === currentId.value)
    if (seg && !busyIds.value.has(seg.id)) void regenerate(seg)
  }
}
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
  return s < 60 ? '预计还需不到 1 分钟' : `预计还需约 ${Math.round(s / 60)} 分钟`
})
const doneCount = computed(() => segments.value.filter((s) => s.current_audio_id).length)
const staleCount = computed(() => segments.value.filter((s) => s.audio_stale).length)
const toGenerate = computed(() => segments.value.filter((s) => needsGeneration(s) && !busyIds.value.has(s.id)))
const generateLabel = computed(() => {
  if (!doneCount.value) return '生成全部'
  const n = toGenerate.value.length
  return n ? `生成 ${n} 段` : '全部已生成'
})
const progress = computed(() => (job.value && job.value.total ? Math.round(((job.value.done + job.value.failed) / job.value.total) * 100) : 0))

// ---- 标题自适应折行 ----
function resizeTitle() {
  const el = titleEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}
watch(titleDraft, () => nextTick(resizeTitle))

// ---- 撤销整体替换 ----
const SOURCE_LABELS: Record<string, string> = { ai: 'AI 助手', web: '网页预处理', restore: '撤销操作' }
const lastSnapshot = computed(() => project.value?.snapshots?.at(-1) ?? null)
const dismissedSnapshot = ref('')
const undoVisible = computed(() => !!lastSnapshot.value && dismissedSnapshot.value !== lastSnapshot.value.created_at)
const ago = (t: string) => {
  const m = Math.round((Date.now() - new Date(t).getTime()) / 60000)
  return m < 1 ? '刚刚' : m < 60 ? `${m} 分钟前` : m < 1440 ? `${Math.round(m / 60)} 小时前` : new Date(t).toLocaleDateString('zh-CN')
}

async function restore() {
  if (!project.value || !lastSnapshot.value) return
  const ok = await confirmDialog({
    title: '恢复上一版分段？',
    message: `恢复为 ${ago(lastSnapshot.value.created_at)}替换前的 ${lastSnapshot.value.segment_count} 段。当前分段会另存一份，可以再撤销回来；已生成的音频会被清除。`,
    confirmText: '恢复',
  })
  if (!ok) return
  restoring.value = true
  try {
    setProject(await api.projects.restoreSegments(props.id))
    toast('已恢复上一版分段')
  } catch (e) {
    fail(e)
  } finally {
    restoring.value = false
  }
}

// ---- 原文和片段对不对得上 ----
// 写在句子里的页码标记不会分页，还会被读出来；边输入边提醒（与后端 sections.py 一致）
const INLINE_MARKER = /【\s*第\s*[0-9一二三四五六七八九十百]+\s*页\s*】/g
const MARKER_LINE = /^\s*【[^】\n]*】\s*$/
const inlineMarkers = computed(() =>
  originalText.value.split(/\r?\n/).filter((l) => !MARKER_LINE.test(l)).flatMap((l) => l.match(INLINE_MARKER) ?? []),
)
const sourceCheck = computed(() => project.value?.source_check ?? null)
/** 片段只覆盖了原文的一小部分：多半是原文改过还没重新预处理 */
const lowCoverage = computed(() => {
  const c = sourceCheck.value?.coverage
  return c != null && c < 0.85 && project.value?.mode === 'conservative' ? Math.round(c * 100) : null
})

function fail(e: unknown) {
  error.value = errorMessage(e)
}

// ---- 外部修改（AI 通过 MCP 改了文稿）时自动刷新 ----
function signature(p: Project) {
  return JSON.stringify([
    p.title, p.voice_id, p.mode, p.subject, p.kind, p.snapshots?.length ?? 0,
    (p.roles ?? []).map((r) => [r.id, r.name, r.voice_id]),
    p.segments.map((s) => [s.id, s.role_id, s.source_text, s.text, s.style, s.speed, s.pause_after_ms, s.pronunciations, s.current_audio_id, s.qc_state]),
  ])
}
let lastSig = ''
function setProject(p: Project) {
  project.value = p
  titleDraft.value = p.title
  lastSig = signature(p)
  void nextTick(resizeTitle)
}

async function watchExternal() {
  if (!project.value || jobActive.value || preprocessing.value || restoring.value) return
  // 正在编辑某个输入框时不打断
  const el = document.activeElement
  if (el && ['TEXTAREA', 'INPUT', 'SELECT'].includes(el.tagName) && el.closest('.editor')) return
  try {
    const p = await api.projects.get(props.id)
    const sig = signature(p)
    if (sig === lastSig) return
    const replaced = (p.snapshots?.length ?? 0) !== (project.value.snapshots?.length ?? 0)
      || p.segments.length !== project.value.segments.length
    const keepLocalOriginal = originalDirty.value
    setProject(p)
    if (!keepLocalOriginal && (!p.segments.length || !showSource.value)) {
      originalText.value = p.original_text
    }
    if (replaced) {
      dismissedSnapshot.value = ''
      showSource.value = false
    }
    toast(replaced ? '分段已在别处整体更新（例如 AI 助手）' : '文稿已在别处更新，已刷新', 'info',
      { ms: 6000, action: replaced ? { label: '撤销', run: restore } : undefined })
  } catch {
    /* 下次再试 */
  }
}

const externalPoll = usePolling(watchExternal, 4000, { pauseWhenHidden: true })

async function pollJob() {
  const active = jobs.value.filter(isJobActive)
  if (!active.length) {
    jobPoll.stop()
    return
  }
  try {
    const fresh = await Promise.all(active.map((j) => api.jobs.get(j.id)))
    const byId = new Map(fresh.map((j) => [j.id, j]))
    const changed = fresh.some((j) => {
      const prev = active.find((a) => a.id === j.id)!
      return j.done + j.failed !== prev.done + prev.failed || !isJobActive(j)
    })
    jobs.value = jobs.value.map((j) => byId.get(j.id) ?? j)
    if (changed) setProject(await api.projects.get(props.id))
    const finished = fresh.filter((j) => !isJobActive(j))
    for (const j of finished) void onJobFinished(j)
    if (!jobActive.value) jobPoll.stop()
  } catch (e) {
    jobPoll.stop()
    fail(e)
  }
}

async function onJobFinished(j: Job) {
  const follow = followUps.get(j.id)
  followUps.delete(j.id)
  if (j.status !== 'completed') return
  if (follow) {
    const seg = segments.value.find((s) => s.id === follow.segId)
    if (!seg) return
    if (j.failed) {
      toast(`第 ${seg.idx + 1} 段生成失败：${j.error}`, 'error')
      return
    }
    if (!seg.current_audio_id || seg.current_audio_id === follow.prevAudioId) return
    // 展开版本列表、标出上一版，并播放新音频
    const page = pageOf.value.get(seg.id)?.index
    if (page != null && collapsedPages.value.has(page)) {
      togglePage(page)
      await nextTick()
    }
    cardRefs.get(seg.id)?.showNewVersion(follow.prevAudioId)
    return
  }
  if (!jobActive.value) {
    toast(j.failed ? `生成结束，${j.failed} 段失败` : '全部生成完成', j.failed ? 'error' : 'ok')
  }
}

const jobPoll = usePolling(pollJob, 1000, { pauseWhenHidden: false })

function track(j: Job) {
  // 之前的任务都结束了：清掉旧的进度和失败信息，从这次开始重新计
  if (!jobActive.value) jobs.value = []
  jobs.value = [...jobs.value, j]
  jobPoll.start()
}

async function load() {
  try {
    const [p, v, e, list, h] = await Promise.all([api.projects.get(props.id), api.voices.list(), api.engines(), api.projects.jobs(props.id), api.health()])
    setProject(p)
    voices.value = v
    engines.value = e
    llmReady.value = h.llm_configured
    useLlm.value = h.llm_configured
    originalText.value = p.original_text
    showSource.value = !p.segments.length
    for (const j of list.filter(isJobActive).reverse()) track(j)
  } catch (err) {
    fail(err)
  }
}

async function update(body: Parameters<typeof api.projects.update>[1]) {
  try {
    setProject(await api.projects.update(props.id, body))
    return true
  } catch (e) {
    fail(e)
    return false
  }
}

async function reloadQuiet() {
  try {
    setProject(await api.projects.get(props.id))
  } catch (e) {
    fail(e)
  }
}

async function setKind(kind: Kind) {
  if (!(await update({ kind }))) return
  if (kind === 'drama' && segments.value.length && !segments.value.some((s) => s.role_id)) {
    notices.value = ['已改为情景剧。原文按「张三：台词」写好后点「重新预处理」，会自动识别角色；也可以在角色面板手动添加，再逐段选说话人。']
  }
}

async function saveOriginal() {
  if (!project.value || !originalDirty.value) return
  savingSource.value = true
  try {
    if (await update({ original_text: originalText.value })) {
      toast('原文已保存')
    }
  } finally {
    savingSource.value = false
  }
}

async function runPreprocess() {
  if (!project.value || !originalText.value.trim()) return
  if (segments.value.length) {
    const ok = await confirmDialog({
      title: '重新预处理？',
      message: '会替换现有全部片段，并删除已生成的音频。替换前的分段会保留一份，可以撤销。',
      confirmText: '重新预处理',
    })
    if (!ok) return
  }
  preprocessing.value = true
  error.value = ''
  notices.value = []
  try {
    await api.projects.update(props.id, { original_text: originalText.value })
    const result = await api.text.preprocess(originalText.value, project.value.mode as Mode, useLlm.value && llmReady.value, project.value.subject as Subject, project.value.kind as Kind, project.value.group_id ?? null)
    setProject(await api.projects.replaceSegments(props.id, result.segments))
    dismissedSnapshot.value = ''
    notices.value = result.warnings
    toast(result.used_llm ? `已用云端 LLM 分为 ${result.segments.length} 段` : `已用规则分为 ${result.segments.length} 段`)
    showSource.value = false
  } catch (e) {
    fail(e)
  } finally {
    preprocessing.value = false
  }
}

// 只生成还没有音频或改过的片段；已经是当前设置生成的片段（包括手选的版本）保持不动
async function generateAll() {
  error.value = ''
  try {
    // 还没有任何音频、也没有任务在跑时才按整篇提交；否则只提交需要生成且不在生成中的片段
    const whole = !doneCount.value && !jobActive.value
    track(await api.projects.generate(props.id, whole ? null : toGenerate.value.map((s) => s.id)))
  } catch (e) {
    fail(e)
  }
}

async function regenerate(seg: Segment) {
  error.value = ''
  try {
    const j = seg.current_audio_id ? await api.segments.regenerate(seg.id) : await api.projects.generate(props.id, [seg.id])
    followUps.set(j.id, { segId: seg.id, prevAudioId: seg.current_audio_id ?? null })
    track(j)
  } catch (e) {
    fail(e)
  }
}

async function cancel() {
  try {
    const done = await Promise.all(jobs.value.filter(isJobActive).map((j) => api.jobs.cancel(j.id)))
    const byId = new Map(done.map((j) => [j.id, j]))
    jobs.value = jobs.value.map((j) => byId.get(j.id) ?? j)
    for (const j of done) followUps.delete(j.id)
    setProject(await api.projects.get(props.id))
  } catch (e) {
    fail(e)
  }
}

async function exportAs(format: ExportFormat) {
  if (!project.value) return
  if (staleCount.value) {
    const ok = await confirmDialog({
      title: `有 ${staleCount.value} 段改过还没重新生成`,
      message: '这些片段导出的会是修改之前的旧音频。建议先点「生成」更新后再导出。',
      confirmText: '仍然导出旧音频',
      cancelText: '先去生成',
    })
    if (!ok) return
  }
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
  const roleChanged = i >= 0 && project.value.segments[i].role_id !== seg.role_id
  if (i >= 0) project.value.segments[i] = seg
  lastSig = signature(project.value)
  if (roleChanged) void reloadQuiet() // 角色面板里的段数跟着变
}

// 「从本页连播」：只连播这一页（筛选后可见的片段），播到页尾停下
const pageScope = ref<number | null>(null)

function pagePlayable(sec: PageSection) {
  return visibleSegments.value.some((s) => s.current_audio_id && pageOf.value.get(s.id)?.index === sec.index)
}

function playPage(sec: PageSection) {
  const first = visibleSegments.value.find((s) => s.current_audio_id && pageOf.value.get(s.id)?.index === sec.index)
  if (!first) return
  pageScope.value = sec.index
  void playSegment(first)
}

function onSegmentEnded(seg: Segment) {
  if (!autoAdvance.value && pageScope.value == null) return
  const list = visibleSegments.value
  const idx = list.findIndex((s) => s.id === seg.id)
  if (idx < 0) return
  const next = list.slice(idx + 1).find((s) => !!s.current_audio_id)
  const here = pageOf.value.get(seg.id)
  const there = next ? pageOf.value.get(next.id) : undefined
  if (pageScope.value != null && (!next || there?.index !== pageScope.value)) {
    pageScope.value = null
    if (here) toast(`${here.label}听完了`, 'ok')
    return
  }
  if (!next) return
  if (here && there && here.index !== there.index) toast(`进入${there.label}`)
  void playSegment(next)
}

async function saveTitle() {
  const title = titleDraft.value.replace(/\r?\n/g, ' ').trim()
  if (!title) {
    titleDraft.value = project.value?.title ?? ''
    return
  }
  titleDraft.value = title
  if (title !== project.value?.title) {
    if (await update({ title })) toast('标题已更新')
  }
}

function onTitleKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter') {
    e.preventDefault()
    titleEl.value?.blur()
  }
}

function onBeforeUnload(e: BeforeUnloadEvent) {
  if (!originalDirty.value) return
  e.preventDefault()
  e.returnValue = ''
}

// 离开本页，或在同一项目里切到上一篇/下一篇（同一路由只换编号，走 update 守卫）
async function confirmLeave() {
  if (!originalDirty.value) return true
  return await confirmDialog({
    title: '原文尚未保存，确定离开？',
    message: '你修改了原文但还没有保存或预处理，离开后这些改动会丢失。',
    confirmText: '放弃并离开',
    cancelText: '留下保存',
    danger: true,
  })
}
onBeforeRouteLeave(confirmLeave)
onBeforeRouteUpdate(confirmLeave)

onMounted(() => {
  window.addEventListener('keydown', onShortcut)
  void load()
  externalPoll.start()
  window.addEventListener('resize', resizeTitle)
  window.addEventListener('beforeunload', onBeforeUnload)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onShortcut)
  window.removeEventListener('resize', resizeTitle)
  window.removeEventListener('beforeunload', onBeforeUnload)
})
</script>

<template>
  <div v-if="project" class="page editor">
    <nav class="crumbs row small" aria-label="位置">
      <template v-if="project.group_id">
        <router-link :to="{ name: 'groups' }" class="back">项目</router-link>
        <span class="faint" aria-hidden="true">›</span>
        <router-link :to="{ name: 'group', params: { id: project.group_id } }" class="back group-link">{{ project.group_name }}</router-link>
        <template v-if="project.neighbors">
          <span class="faint" aria-hidden="true">›</span>
          <span class="faint">第 {{ project.neighbors.index }}/{{ project.neighbors.total }} 篇</span>
        </template>
      </template>
      <router-link v-else :to="{ name: 'projects', query: { group: 'none' } }" class="back">← 未归项目的文稿</router-link>
      <div class="spacer" />
      <template v-if="project.neighbors && project.neighbors.total > 1">
        <router-link
          v-if="project.neighbors.prev"
          :to="{ name: 'project', params: { id: project.neighbors.prev.id } }"
          class="btn small ghost sib"
          :title="`上一篇：${project.neighbors.prev.title}`"
        >‹ 上一篇</router-link>
        <span v-else class="btn small ghost sib off" aria-disabled="true">‹ 上一篇</span>
        <router-link
          v-if="project.neighbors.next"
          :to="{ name: 'project', params: { id: project.neighbors.next.id } }"
          class="btn small ghost sib"
          :title="`下一篇：${project.neighbors.next.title}`"
        >下一篇 ›</router-link>
        <span v-else class="btn small ghost sib off" aria-disabled="true">下一篇 ›</span>
      </template>
    </nav>
    <textarea
      ref="titleEl"
      v-model="titleDraft"
      class="title"
      rows="1"
      aria-label="文稿标题"
      @blur="saveTitle"
      @keydown="onTitleKeydown"
    />

    <div class="settings">
      <label class="field" title="情景剧按「角色：台词」分角色，每个角色一个音色">类型
        <select :value="project.kind" @change="setKind(($event.target as HTMLSelectElement).value as Kind)">
          <option value="lecture">讲课（单人）</option>
          <option value="drama">情景剧（多角色）</option>
        </select>
      </label>
      <label class="field">{{ isDrama ? '旁白音色' : '音色' }}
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
      <div v-if="engine" class="faint small caps">
        <span class="nowrap">{{ engine.name }}</span> ·
        <span class="nowrap">语速{{ engine.capabilities.speed_control ? '原生' : '后处理' }}</span> ·
        <span class="nowrap">读音控制{{ engine.capabilities.pinyin_input ? '支持' : '不支持' }}</span> ·
        <span class="nowrap">语气靠{{ engine.capabilities.emotion_control === 'reference' ? '参考录音' : '模型控制' }}</span>
      </div>
    </div>

    <div class="stack">
      <Transition name="fade">
        <div v-if="undoVisible && lastSnapshot" class="notice info undo">
          <span>
            分段由<b>{{ SOURCE_LABELS[lastSnapshot.source] ?? lastSnapshot.source }}</b>于{{ ago(lastSnapshot.created_at) }}整体替换，替换前共 {{ lastSnapshot.segment_count }} 段。
          </span>
          <span class="spacer" />
          <button class="btn small" :disabled="restoring || jobActive" @click="restore">{{ restoring ? '恢复中…' : '撤销' }}</button>
          <button class="btn small ghost" aria-label="不再提示" @click="dismissedSnapshot = lastSnapshot.created_at">×</button>
        </div>
      </Transition>
      <div v-if="voiceProblem" class="warn">{{ voiceProblem }}</div>
      <div v-if="error" class="error row">{{ error }} <span class="spacer" /><button class="btn small link" @click="error = ''">关闭</button></div>
      <div v-for="(n, i) in notices" :key="`${i}-${n}`" class="warn row">
        <span>{{ n }}</span>
        <span class="spacer" />
        <button class="btn small link" aria-label="关闭提示" @click="notices.splice(i, 1)">关闭</button>
      </div>

      <section class="card source">
        <div class="row">
          <h2>原文</h2>
          <span v-if="originalDirty" class="badge warning plain">未保存</span>
          <span v-else-if="segments.length && !showSource" class="muted small" :title="sourceCheck?.coverage != null ? `片段覆盖了原文正文的 ${Math.round(sourceCheck.coverage * 100)}%（忽略标点）` : ''">
            {{ project.original_text.length }} 字<template v-if="sourceCheck?.pages"> · {{ sourceCheck.pages }} 页</template> · 分为 {{ segments.length }} 段<template v-if="sourceCheck?.coverage != null && !lowCoverage"> · 与原文一致</template>
          </span>
          <span v-if="lowCoverage != null && !originalDirty" class="badge warning plain" title="保守模式下片段应与原文几乎一致；差得多通常是原文改过还没重新预处理">片段只对上原文的 {{ lowCoverage }}%</span>
          <div class="spacer" />
          <button v-if="segments.length" class="btn small ghost" @click="showSource = !showSource">{{ showSource ? '收起' : '展开' }}</button>
        </div>
        <template v-if="showSource">
          <textarea
            v-model="originalText"
            rows="10"
            :placeholder="isDrama ? DRAMA_PLACEHOLDER : LECTURE_PLACEHOLDER"
          />
          <p v-if="isDrama" class="tip small muted">
            「张三：」这样的说话人标记和单独一行的（舞台说明）不会读出来；预处理时自动建好角色，再在下方角色面板里给每个角色选音色。
          </p>
          <p class="tip small muted">
            页码标记要<b>独占一行</b>，如「【第 3 页】」：不会被读出来，片段按页分组，交付包也按页给出时间。
          </p>
          <div v-if="inlineMarkers.length" class="warn small">
            {{ inlineMarkers.join('、') }} 和正文写在同一行，不会被当作分页，还会被读出来。请把它单独放一行。
          </div>
          <div class="row">
            <label class="check small" :class="{ faint: !llmReady }">
              <input v-model="useLlm" type="checkbox" :disabled="!llmReady" />
              用云端 LLM 断句、判断语气
              <router-link v-if="!llmReady" :to="{ name: 'settings', query: { tab: 'llm' } }">（未配置，去设置）</router-link>
            </label>
            <div class="spacer" />
            <button v-if="originalDirty" class="btn" :disabled="savingSource || preprocessing" @click="saveOriginal">
              {{ savingSource ? '保存中…' : '保存原文' }}
            </button>
            <button class="btn primary" :disabled="preprocessing || jobActive || !originalText.trim()" @click="runPreprocess">
              {{ preprocessing ? `处理中 ${preprocessElapsed}` : segments.length ? '重新预处理' : '智能预处理' }}
            </button>
          </div>
          <p v-if="preprocessing" class="tip small muted" role="status">
            {{ useLlm && llmReady ? '云端 LLM 正在断句、判断语气，通常 1–3 分钟，长文稿更久。' : '正在按规则断句，通常几秒钟。' }}
            结果回来后会自动替换片段；处理期间请不要关闭或离开这个页面。
          </p>
          <p class="tip small muted">
            也可以在 AI 对话里处理：配置好 <router-link :to="{ name: 'settings', query: { tab: 'ai' } }">AI 接入</router-link> 后，
            对 AI 说「用 DubDesk 处理文稿《{{ project.title }}》」，结果会自动出现在这里。
          </p>
        </template>
      </section>

      <RolePanel
        v-if="isDrama"
        :project-id="project.id"
        :roles="project.roles ?? []"
        :voices="voices"
        :in-group="!!project.group_id"
        :narrator-voice-id="project.voice_id"
        :has-narrator="segments.some((s) => !s.role_id)"
        @changed="reloadQuiet"
        @error="(m: string) => (error = m)"
      />

      <section v-if="segments.length" class="toolbar">
        <div class="row">
          <h2>片段</h2>
          <span class="muted small">已生成 {{ doneCount }} / {{ segments.length }}<template v-if="qcSummary"> · {{ qcSummary }}</template><template v-if="staleCount"> · <span class="stale">{{ staleCount }} 段待重新生成</span></template></span>
          <div class="spacer" />
          <template v-if="jobActive">
            <span class="badge running">{{ STATUS_LABELS[job!.status] }} {{ job!.done + job!.failed }}/{{ job!.total }}</span>
            <span v-if="etaText" class="muted small">{{ etaText }}</span>
            <button class="btn small" @click="cancel">取消</button>
          </template>
          <button
            class="btn"
            :class="{ primary: toGenerate.length }"
            :disabled="!!voiceProblem || !toGenerate.length"
            :title="toGenerate.length ? '只生成还没有音频或改过的片段，已生成的保持不动' : '所有片段都是按当前设置生成的；要换一版请在片段里点「重新生成」'"
            @click="generateAll"
          >{{ generateLabel }}</button>
          <div class="export row">
            <button
              class="btn"
              :class="{ primary: !toGenerate.length && doneCount === segments.length }"
              :disabled="!!exporting || doneCount < segments.length"
              :title="doneCount < segments.length ? '全部片段生成后才能导出' : '整篇音频、按页时间轴（manifest.json）、SRT 字幕和分段音频，供剪辑或其他程序使用'"
              @click="exportAs('package')"
            >{{ exporting === 'package' ? '打包中…' : exporting ? '导出中…' : '导出交付包' }}</button>
            <MenuButton
              label="▾"
              aria-label="导出其他格式"
              :disabled="!!exporting || doneCount < segments.length"
              :items="[
                { label: '只导出整篇 WAV', run: () => exportAs('wav'), title: '一个音频文件，不含分页和字幕' },
                { label: '只导出整篇 MP3', run: () => exportAs('mp3'), title: '体积小，适合发给别人试听' },
              ]"
            />
          </div>
        </div>
        <div v-if="doneCount" class="row filters">
          <label class="check small" title="回检未通过、未回检，或有多音字等风险提示、还没标为听过的片段；改过待重新生成的片段也会留在列表里">
            <input v-model="onlySuspicious" type="checkbox" /> 只看需要试听的（还剩 {{ listenCount }} 段）
          </label>
          <label class="check small" title="当前片段播完后自动播放下一段已生成的音频">
            <input v-model="autoAdvance" type="checkbox" /> 自动连播下一段
          </label>
          <span class="spacer" />
          <button type="button" class="btn small link" :aria-expanded="showShortcuts" @click="showShortcuts = !showShortcuts">快捷键</button>
        </div>
        <p v-if="doneCount && showShortcuts" class="shortcuts small muted">
          <kbd>空格</kbd> 播放 / 暂停　<kbd>回车</kbd> 标为听过并播下一段　<kbd>J</kbd> / <kbd>K</kbd> 下一段 / 上一段　<kbd>R</kbd> 重新生成这一段　<kbd>?</kbd> 显示 / 隐藏说明
          <span class="faint">（在输入框里打字时不生效；勾上「只看需要试听的」后，回车会一路听到最后一段）</span>
        </p>
        <nav v-if="visiblePages.length > 1" class="row page-nav" aria-label="跳到页">
          <button
            v-for="r in visiblePages"
            :key="r.key"
            type="button"
            class="page-chip"
            :class="{ listen: r.kind === 'page' && r.listen }"
            :title="r.kind === 'page' ? `${r.section.label}：${r.total} 段${r.listen ? `，${r.listen} 段需试听` : ''}` : ''"
            @click="r.kind === 'page' && jumpToPage(r.section.index)"
          >{{ r.kind === 'page' ? r.section.label.replace(/^第\s*(\S+)\s*页$/, '$1') : '' }}</button>
          <span class="spacer" />
          <button type="button" class="btn small link" @click="toggleAllPages">{{ allCollapsed ? '全部展开' : '全部收起' }}</button>
        </nav>
        <div v-if="originalDirty && sections.length" class="faint small">原文有未保存的修改，分页仍按已保存的原文显示。</div>
        <div v-if="job && (jobActive || job.failed)" class="progress"><div :style="{ width: progress + '%' }" /></div>
        <div v-if="job && job.failed" class="error small">{{ job.failed }} 段生成失败：{{ job.error }}</div>
      </section>

      <template v-for="row in pageRows" :key="row.key">
        <div v-if="row.kind === 'page'" :id="`page-${row.section.index}`" class="page-head">
          <button
            type="button"
            class="page-toggle"
            :aria-expanded="!collapsedPages.has(row.section.index)"
            :title="collapsedPages.has(row.section.index) ? '展开这一页' : '收起这一页'"
            @click="togglePage(row.section.index)"
          >
            <span class="caret" aria-hidden="true">{{ collapsedPages.has(row.section.index) ? '▸' : '▾' }}</span>
            <h3>{{ row.section.label }}</h3>
          </button>
          <span class="muted small">{{ row.total }} 段</span>
          <span v-if="row.listen" class="badge warning plain">{{ row.listen }} 段需试听</span>
          <span class="spacer" />
          <button
            v-if="pagePlayable(row.section)"
            class="btn small ghost"
            :title="onlySuspicious ? '连播这一页需要试听的片段，播完这一页停下' : '连播这一页的片段，播完这一页停下'"
            @click="playPage(row.section)"
          >从本页连播</button>
        </div>
        <SegmentCard
          v-else
          :ref="(el) => setCardRef(row.segment.id, el)"
          :segment="row.segment"
          :locked="busyIds.has(row.segment.id)"
          :current="row.segment.id === currentId"
          :pinyin-supported="!!engine?.capabilities.pinyin_input"
          :roles="isDrama ? project.roles ?? [] : null"
          @updated="onUpdated"
          @regenerate="regenerate"
          @ended="onSegmentEnded"
          @played="(s: Segment) => (currentId = s.id)"
          @error="(m: string) => (error = m)"
        />
      </template>
      <div v-if="onlySuspicious && !visibleSegments.length" class="empty small">没有需要试听的片段 🎉</div>
    </div>
  </div>
  <div v-else class="page">
    <div v-if="error" class="error">{{ error }}</div>
    <div v-else class="stack">
      <div class="skeleton" style="height: 44px; width: 40%" />
      <div class="skeleton" style="height: 64px" />
      <div class="skeleton" style="height: 160px" />
      <div class="skeleton" style="height: 120px" />
    </div>
  </div>
</template>

<style scoped>
.back { color: var(--muted); }
.crumbs { gap: 6px; flex-wrap: nowrap; min-width: 0; }
.group-link { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 40vw; }
.sib { flex: none; color: var(--muted); }
.sib:hover { text-decoration: none; color: var(--text); }
.sib.off { opacity: 0.35; cursor: default; }
.title { display: block; width: 100%; font-family: var(--font-serif); font-size: 34px; line-height: 1.25; padding: 4px 0; margin: 8px 0 20px; border: none; border-bottom: 1px solid transparent; border-radius: 0; background: transparent; resize: none; overflow: hidden; }
.title:hover { border-bottom-color: var(--border); }
.title:focus { border-bottom-color: var(--text); box-shadow: none; }
.settings { display: flex; flex-wrap: wrap; gap: 16px 20px; align-items: flex-end; padding-bottom: 24px; margin-bottom: 24px; border-bottom: 1px solid var(--border); }
.caps { flex: 1; min-width: 200px; text-align: right; }
.source { padding: 18px 22px; display: flex; flex-direction: column; gap: 12px; }
.tip { margin: 0; }
.toolbar { position: sticky; top: 0; z-index: 5; background: var(--bg); padding: 14px 0 12px; margin-top: 28px !important; display: flex; flex-direction: column; gap: 10px; border-bottom: 1px solid var(--border); }
.export { gap: 4px; }
.shortcuts { margin: 0; line-height: 2; }
.shortcuts kbd { font: inherit; font-size: 12px; padding: 0 6px; border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 4px; background: var(--surface); color: var(--text); }
.filters { gap: 16px; }
.stale { color: var(--warn); }
.page-head { display: flex; align-items: baseline; gap: 10px; margin: 18px 0 -4px; padding-bottom: 6px; border-bottom: 1px solid var(--border); }
.page-toggle { display: inline-flex; align-items: baseline; gap: 6px; background: none; border: none; padding: 0; color: var(--text); cursor: pointer; font: inherit; }
.page-toggle .caret { color: var(--faint); width: 12px; }
.page-head { scroll-margin-top: 170px; }
.page-nav { gap: 4px; flex-wrap: wrap; align-items: center; }
.page-chip { min-width: 28px; height: 24px; padding: 0 6px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); color: var(--muted); font-size: 12.5px; cursor: pointer; }
.page-chip:hover { border-color: var(--border-strong); color: var(--text); }
.page-chip.listen { border-color: var(--warn); color: var(--warn); background: var(--warn-soft); }
.page-head h3 { margin: 0; font-family: var(--font-serif); font-size: 18px; font-weight: 600; }
.undo b { font-weight: 600; margin: 0 2px; }
@media (max-width: 860px) {
  .title { font-size: 24px; }
  .toolbar { top: var(--mobile-bar-h, 88px); }
  .caps { text-align: left; }
}
</style>
