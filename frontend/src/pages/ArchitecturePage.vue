<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, errorMessage, type GeneralSettings, type McpSettings, type SystemStatus } from '../api/client'
import QcFunnelDiagram from '../components/arch/QcFunnelDiagram.vue'
import SystemArchDiagram from '../components/arch/SystemArchDiagram.vue'
import TextPipelineDemo from '../components/arch/TextPipelineDemo.vue'
import WorkflowDiagram from '../components/arch/WorkflowDiagram.vue'
import { usePolling } from '../composables'
import { DB_TABLES, EXPORT_TREE, PRINCIPLES, TECH_GROUPS } from '../data/architectureData'

const SECTIONS = [
  { id: 'sec-workflow', label: '工作流程' },
  { id: 'sec-text', label: '文本处理' },
  { id: 'sec-arch', label: '系统结构' },
  { id: 'sec-qc', label: '自动质检' },
  { id: 'sec-tech', label: '技术选型' },
] as const

const activeSec = ref<string>(SECTIONS[0].id)
const status = ref<SystemStatus | null>(null)
const mcp = ref<McpSettings | null>(null)
const general = ref<GeneralSettings | null>(null)
const liveError = ref('')

async function loadLive() {
  const [sRes, mRes, gRes] = await Promise.allSettled([
    api.system.status(),
    api.settings.mcp(),
    api.settings.general(),
  ])
  if (sRes.status === 'fulfilled') {
    status.value = sRes.value
    liveError.value = ''
  } else {
    liveError.value = errorMessage(sRes.reason)
  }
  if (mRes.status === 'fulfilled') mcp.value = mRes.value
  if (gRes.status === 'fulfilled') general.value = gRes.value
}

const livePoll = usePolling(loadLive, 20_000, { pauseWhenHidden: true })

function scrollTo(id: string) {
  activeSec.value = id
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// 当前章节：标题已经越过视口上方 30% 那条线的最后一个章节；滚到页底时取最后一个。
// 只读 5 个元素的位置，直接在 scroll 里算即可
function syncActiveSection() {
  const line = window.innerHeight * 0.3
  let current: string = SECTIONS[0].id
  for (const s of SECTIONS) {
    const el = document.getElementById(s.id)
    if (el && el.getBoundingClientRect().top <= line) current = s.id
  }
  const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4
  activeSec.value = atBottom ? SECTIONS[SECTIONS.length - 1].id : current
}
onMounted(() => {
  void loadLive()
  livePoll.start()
  window.addEventListener('scroll', syncActiveSection, { passive: true })
  syncActiveSection()
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', syncActiveSection)
})
</script>

<template>
  <div class="page arch-page">
    <header class="page-head">
      <div>
        <h1>原理与架构</h1>
        <p class="lead">一篇讲稿怎样变成可以交付的音频：经过哪些步骤、各部分怎么分工、用了哪些技术。</p>
      </div>
    </header>

    <dl class="principles">
      <div v-for="p in PRINCIPLES" :key="p.id" class="principle">
        <dt>{{ p.title }}</dt>
        <dd>{{ p.desc }}</dd>
      </div>
    </dl>

    <!-- 吸顶的章节导航；用按钮滚动，避免改动 hash 路由 -->
    <nav class="sec-nav" aria-label="章节">
      <button
        v-for="s in SECTIONS"
        :key="s.id"
        type="button"
        :class="{ on: activeSec === s.id }"
        :aria-current="activeSec === s.id ? 'true' : undefined"
        @click="scrollTo(s.id)"
      >
        {{ s.label }}
      </button>
    </nav>

    <section id="sec-workflow" class="arch-sec">
      <header class="sec-head">
        <h2>工作流程</h2>
        <p>一篇讲稿从粘贴到交付要经过六步。点开一步，可以看到它的输入、输出和具体做法。</p>
      </header>
      <WorkflowDiagram :retry="general" />
    </section>

    <section id="sec-text" class="arch-sec">
      <header class="sec-head">
        <h2>文本处理</h2>
        <p>一句讲稿要先变成 TTS 能读准的文字。读法依次来自发音词典、学科规则（通用的日期和金额交给 <code>wetext</code>）和 LLM，前面的说了算；LLM 的输出还要经过程序检查。</p>
      </header>
      <TextPipelineDemo />
    </section>

    <section id="sec-arch" class="arch-sec">
      <header class="sec-head">
        <h2>系统结构</h2>
        <p>所有部分都在一台电脑上运行，FastAPI 同时提供网页和接口。TTS 和 ASR 各在一个子进程里，依赖互不干扰，空闲时卸载。图上的状态来自当前服务，每 20 秒更新一次。</p>
      </header>
      <SystemArchDiagram :status="status" :mcp="mcp" :general="general" :live-error="liveError" />
    </section>

    <section id="sec-qc" class="arch-sec">
      <header class="sec-head">
        <h2>自动质检</h2>
        <p>质检不是为了替代人耳，而是让你不必每段都听：三层检查把需要人听的片段挑出来，其余的可以放心跳过。</p>
      </header>
      <QcFunnelDiagram :retry="general" />
    </section>

    <section id="sec-tech" class="arch-sec">
      <header class="sec-head">
        <h2>技术选型</h2>
        <p>用到的库和版本、数据库里的表，以及交付包里的文件。</p>
      </header>

      <div class="tech-grid">
        <div v-for="g in TECH_GROUPS" :key="g.id" class="card tech-card">
          <h3>{{ g.title }}</h3>
          <ul class="tech-items">
            <li v-for="it in g.items" :key="it.name">
              <span class="tech-name">{{ it.name }}</span>
              <span v-if="it.version" class="tech-ver mono">{{ it.version }}</span>
              <span class="tech-role muted">{{ it.role }}</span>
            </li>
          </ul>
          <p class="tech-why small muted">{{ g.rationale }}</p>
        </div>
      </div>

      <div class="contract-grid">
        <div class="card contract-card">
          <div class="contract-head">
            <h3>数据库</h3>
            <code class="small">backend/app/models/</code>
          </div>
          <table class="db-table">
            <tbody>
              <tr v-for="t in DB_TABLES" :key="t.name">
                <td class="db-name"><code>{{ t.name }}</code><span class="muted">{{ t.role }}</span></td>
                <td class="db-fields mono muted">{{ t.keyFields }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="card contract-card">
          <div class="contract-head">
            <h3>交付包</h3>
            <code class="small">shared/export.schema.json</code>
          </div>
          <p class="small muted">剪辑工程和课件视频工具只需要读这个 ZIP，不用关心 DubDesk 的数据库和接口。</p>
          <ul class="tree">
            <li
              v-for="item in EXPORT_TREE"
              :key="item.path"
              :style="{ paddingLeft: `${item.indent * 18}px` }"
            >
              <span class="tree-path mono" :class="{ dir: item.isDir }">{{ item.path }}</span>
              <span class="small muted">{{ item.desc }}</span>
            </li>
          </ul>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* 设计原则：两列纯文字，细线分隔 */
.principles {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 40px;
  margin: 28px 0 40px; border-top: 1px solid var(--border);
}
.principle { padding: 16px 0 18px; border-bottom: 1px solid var(--border); }
.principle dt { font-family: var(--font-serif); font-size: 16px; color: var(--text); }
.principle dd { margin: 4px 0 0; color: var(--muted); font-size: 13.5px; }

/* 章节导航：和主导航一样只用文字，当前项下划线 */
.sec-nav {
  position: sticky; top: 0; z-index: 15;
  display: flex; gap: 24px; overflow-x: auto; scrollbar-width: none;
  margin: 0 0 40px; padding-top: 10px;
  background: var(--bg); border-bottom: 1px solid var(--border);
}
.sec-nav button {
  flex: none; padding: 6px 0 10px; border: none; background: none; cursor: pointer;
  font-size: 14px; color: var(--muted); border-bottom: 2px solid transparent; margin-bottom: -1px;
}
.sec-nav button:hover { color: var(--text); }
.sec-nav button.on { color: var(--text); border-bottom-color: var(--ink); }

.arch-sec { display: flex; flex-direction: column; gap: 20px; scroll-margin-top: 64px; }
.arch-sec + .arch-sec { margin-top: 64px; }
.sec-head h2 { font-size: 24px; }
.sec-head p { margin: 6px 0 0; color: var(--muted); max-width: 720px; }

/* 技术选型 */
.tech-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }
.tech-card { padding: 20px 22px; display: flex; flex-direction: column; gap: 12px; }
.tech-card h3, .contract-card h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }
.tech-items { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.tech-items li {
  display: grid; grid-template-columns: 1fr auto; column-gap: 8px;
  padding: 7px 0; border-top: 1px solid var(--border);
}
.tech-items li:first-child { border-top: none; padding-top: 0; }
.tech-name { font-weight: 500; }
.tech-ver { font-size: 12px; color: var(--faint); align-self: center; }
.tech-role { grid-column: 1 / -1; font-size: 13px; }
.tech-why { margin: auto 0 0; padding-top: 10px; border-top: 1px solid var(--border); }

.contract-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
.contract-card { padding: 20px 22px; display: flex; flex-direction: column; gap: 10px; }
.contract-card p { margin: 0; }
.contract-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

.db-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.db-table td { padding: 8px 0; border-top: 1px solid var(--border); vertical-align: top; }
.db-table tr:first-child td { border-top: none; }
.db-name { white-space: nowrap; padding-right: 16px !important; }
.db-name code { margin-right: 8px; }
.db-fields { font-size: 11.5px; word-break: break-word; }

.tree { list-style: none; margin: 0; padding: 12px 14px; background: var(--surface-2); border-radius: var(--radius-s); }
.tree li { display: flex; flex-direction: column; padding: 4px 0; }
.tree-path { font-size: 13px; }
.tree-path.dir { font-weight: 600; }

@media (max-width: 860px) {
  .sec-nav { top: var(--mobile-bar-h, 0px); }
  .arch-sec { scroll-margin-top: calc(var(--mobile-bar-h, 0px) + 56px); }
}

@media (max-width: 760px) {
  .principles { grid-template-columns: 1fr; }
  .arch-sec + .arch-sec { margin-top: 48px; }
  .tech-card, .contract-card { padding: 16px; }
  .db-name { white-space: normal; }
}
</style>
