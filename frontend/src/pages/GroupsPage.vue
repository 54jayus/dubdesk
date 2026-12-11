<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, errorMessage, type Group, type GroupSuggestion, type ProjectListItem, type Voice } from '../api/client'
import { toast } from '../ui'
import { fmtDuration, fmtWhen } from '../groupView'

/** 首页：项目卡片。点进去是项目工作台，只看这个项目的文稿。 */
const router = useRouter()
const groups = ref<Group[]>([])
const projects = ref<ProjectListItem[]>([])
const suggestions = ref<GroupSuggestion[]>([])
const voices = ref<Voice[]>([])
const loaded = ref(false)
const error = ref('')
const name = ref('')
const creating = ref(false)

const ungrouped = computed(() => projects.value.filter((p) => !p.group_id))
// 最近修改的项目在前，没有文稿的新项目排在最后
const sorted = computed(() =>
  groups.value.slice().sort((a, b) => (b.updated_at ?? b.created_at).localeCompare(a.updated_at ?? a.created_at)),
)
const needVoice = computed(() => loaded.value && !voices.value.some((v) => v.references.length))

const pct = (g: Group) => (g.segment_count ? Math.round(((g.done_count ?? 0) / g.segment_count) * 100) : 0)
function progressText(g: Group) {
  if (!g.project_count) return '还没有文稿'
  if (!g.segment_count) return `${g.project_count} 篇 · 还没分段`
  return `${g.project_count} 篇 · 已生成 ${g.done_count}/${g.segment_count} 段`
}

async function load() {
  try {
    ;[groups.value, projects.value, suggestions.value, voices.value] = await Promise.all([
      api.groups.list(), api.projects.list(), api.groups.suggestions(), api.voices.list(),
    ])
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

async function create() {
  const n = name.value.trim()
  if (!n) return
  creating.value = true
  try {
    const g = await api.groups.create(n)
    router.push({ name: 'group', params: { id: g.id } })
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    creating.value = false
  }
}

// 按标题前缀整理未分组的文稿：「ICU科普·第1集」→ 项目「ICU科普」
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
  } catch (e) {
    toast(errorMessage(e), 'error')
  } finally {
    organizing.value = false
    await load()
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div>
        <h1>项目</h1>
        <p class="lead">一个项目放一部片子的全部文稿，比如一部科普动画的各集、各镜头。进入项目后只看这个项目的内容。</p>
      </div>
      <div class="spacer" />
      <router-link to="/projects" class="small">全部文稿 →</router-link>
    </header>

    <form class="create" @submit.prevent="create">
      <input v-model="name" maxlength="100" placeholder="新项目名，例如：ICU 科普动画" aria-label="新项目名" />
      <button class="btn primary" :disabled="creating || !name.trim()">{{ creating ? '创建中…' : '新建项目' }}</button>
    </form>

    <div v-if="error" class="error">{{ error }}</div>

    <div v-if="needVoice" class="warn">
      还没有可用的音色：先上传一段说话人的参考录音，才能生成配音。
      <router-link to="/voices">去建音色 →</router-link>
    </div>

    <section v-if="loaded && showSuggestions" class="suggest row small" aria-label="整理建议">
      <span>
        可以按标题把 {{ suggestions.reduce((n, s) => n + s.project_ids.length, 0) }} 篇未分组的文稿整理成项目：
        <template v-for="(s, i) in suggestions.slice(0, 4)" :key="s.name"><template v-if="i">、</template>「{{ s.name }}」{{ s.project_ids.length }} 篇<template v-if="s.group_id">（归入已有项目）</template></template><template v-if="suggestions.length > 4"> 等 {{ suggestions.length }} 个</template>
      </span>
      <div class="spacer" />
      <button type="button" class="btn small primary" :disabled="organizing" @click="applySuggestions">{{ organizing ? '整理中…' : '一键整理' }}</button>
      <button type="button" class="btn small link" @click="dismissSuggestions">不用了</button>
    </section>

    <div v-if="!loaded" class="cards">
      <div v-for="i in 3" :key="i" class="skeleton" style="height: 168px" />
    </div>
    <ul v-else-if="groups.length || ungrouped.length" class="cards">
      <li v-for="g in sorted" :key="g.id">
        <router-link :to="{ name: 'group', params: { id: g.id } }" class="card gcard">
          <div class="g-name">{{ g.name }}</div>
          <p v-if="g.description" class="g-desc muted small">{{ g.description }}</p>
          <div class="spacer" />
          <div class="g-stats small muted">
            <span>{{ progressText(g) }}</span>
            <span v-if="fmtDuration(g.duration)" class="nowrap">时长 {{ fmtDuration(g.duration) }}</span>
          </div>
          <div class="progress" :aria-label="`已生成 ${pct(g)}%`"><div :style="{ width: pct(g) + '%' }" /></div>
          <div class="faint small">{{ g.updated_at ? `${fmtWhen(g.updated_at)} 修改` : `${fmtWhen(g.created_at)} 新建` }}</div>
        </router-link>
      </li>
      <li v-if="ungrouped.length">
        <router-link :to="{ name: 'projects', query: { group: 'none' } }" class="card gcard loose">
          <div class="g-name">未归项目的文稿</div>
          <p class="g-desc muted small">没放进任何项目的文稿。可以在「全部文稿」里勾选后移进项目。</p>
          <div class="spacer" />
          <div class="g-stats small muted"><span>{{ ungrouped.length }} 篇</span></div>
        </router-link>
      </li>
    </ul>
    <div v-else class="empty">
      <h2>还没有项目</h2>
      <p>在上方输入项目名，新建第一个项目，再在项目里一篇篇添加文稿。</p>
    </div>
  </div>
</template>

<style scoped>
.create { display: flex; gap: 10px; margin: 28px 0 32px; }
.create input { flex: 1; padding: 10px 14px; font-size: 15px; }
.warn { margin-bottom: 20px; }
.suggest { gap: 8px; padding: 10px 14px; margin: -12px 0 24px; background: var(--surface-2); border-radius: var(--radius-s); line-height: 1.6; }
.cards { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 16px; }
.gcard { display: flex; flex-direction: column; gap: 10px; height: 100%; min-height: 168px; padding: 18px 20px 16px; color: var(--text); transition: border-color 0.15s, transform 0.25s var(--ease-out); }
.gcard:hover { text-decoration: none; border-color: var(--border-strong); transform: translateY(-2px); }
.gcard.loose { background: transparent; border-style: dashed; box-shadow: none; }
.g-name { font-family: var(--font-serif); font-size: 20px; line-height: 1.35; overflow-wrap: anywhere; }
.g-desc { margin: 0; line-height: 1.6; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.g-stats { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
@media (max-width: 760px) {
  .create { flex-direction: column; }
}
</style>
