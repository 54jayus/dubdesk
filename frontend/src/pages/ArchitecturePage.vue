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
  { id: 'sec-workflow', num: '01', label: '配音工作流' },
  { id: 'sec-text', num: '02', label: '文本流水线' },
  { id: 'sec-arch', num: '03', label: '系统架构' },
  { id: 'sec-qc', num: '04', label: '三层质检' },
  { id: 'sec-tech', num: '05', label: '技术框架' },
] as const

const activeSec = ref<string>(SECTIONS[0].id)
const status = ref<SystemStatus | null>(null)
const mcp = ref<McpSettings | null>(null)
const general = ref<GeneralSettings | null>(null)
const liveError = ref('')
const refreshing = ref(false)

async function loadLive() {
  refreshing.value = true
  try {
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
  } finally {
    refreshing.value = false
  }
}

const livePoll = usePolling(loadLive, 20_000, { pauseWhenHidden: true })

function scrollTo(id: string) {
  activeSec.value = id
  const el = document.getElementById(id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

let observer: IntersectionObserver | null = null

onMounted(() => {
  void loadLive()
  livePoll.start()

  observer = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((e) => e.isIntersecting)
        .sort((a, b) => b.intersectionRatio - a.intersectionRatio)
      if (visible[0]?.target.id) activeSec.value = visible[0].target.id
    },
    { rootMargin: '-18% 0px -58% 0px', threshold: [0.1, 0.35, 0.6] },
  )
  for (const s of SECTIONS) {
    const el = document.getElementById(s.id)
    if (el) observer.observe(el)
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
})
</script>

<template>
  <div class="page arch-page">
    <!-- Hero 导览区 -->
    <header class="hero">
      <div class="hero-top">
        <div>
          <div class="eyebrow">Architecture &amp; Workflow</div>
          <h1>原理与架构</h1>
          <p class="lead">
            从讲稿粘贴、学科规则规范化、本地声音克隆推理、三层自动质检到按页时间轴交付——用交互式图解拆解 DubDesk 的工作流、系统边界与技术选型。
          </p>
        </div>
        <div class="hero-actions">
          <span v-if="status" class="badge plain info mono">DubDesk v{{ status.version }}</span>
          <button type="button" class="btn small" :disabled="refreshing" @click="loadLive">
            {{ refreshing ? '刷新状态中…' : '刷新运行态' }}
          </button>
        </div>
      </div>

      <!-- 四项核心设计原则 -->
      <div class="principle-grid">
        <article v-for="p in PRINCIPLES" :key="p.id" class="card principle-card" :class="`tone-${p.tone}`">
          <div class="row">
            <span class="p-num mono">{{ p.num }}</span>
            <h3>{{ p.title }}</h3>
          </div>
          <p class="small muted">{{ p.desc }}</p>
        </article>
      </div>
    </header>

    <!-- 吸顶页内锚点导航（使用 button 避免触发 hash 路由跳转） -->
    <nav class="sec-nav" aria-label="页面章节导航">
      <button
        v-for="s in SECTIONS"
        :key="s.id"
        type="button"
        class="sec-pill"
        :class="{ on: activeSec === s.id }"
        @click="scrollTo(s.id)"
      >
        <span class="mono sec-num">{{ s.num }}</span>
        <span>{{ s.label }}</span>
      </button>
    </nav>

    <div class="sections">
      <!-- 01 端到端配音工作流 -->
      <section id="sec-workflow" class="arch-sec">
        <div class="sec-head">
          <span class="sec-eyebrow mono tone-pine">SECTION 01 · WORKFLOW</span>
          <h2>端到端配音工作流与双入口协作</h2>
          <p class="muted">
            覆盖「文稿分页 → 预处理 → 校对锁定 → 本地 GPU 合成 → 三层自动质检 → 交付包导出」全链路；同时支持浏览器工作台与外部 AI 客户端（MCP）两种操作方式。
          </p>
        </div>
        <WorkflowDiagram :retry="general" />
      </section>

      <!-- 02 文本流水线可视化 -->
      <section id="sec-text" class="arch-sec">
        <div class="sec-head">
          <span class="sec-eyebrow mono tone-amber">SECTION 02 · TEXT PIPELINE</span>
          <h2>一条讲稿语句的六级变形记</h2>
          <p class="muted">
            遵循「确定性优先」：通用日期与金额交由 <code>wetext</code>，工科公式与单位走可查证的学科规则表，人工词典拥有最高优先级，并由程序对 LLM 输出执行忠实度门禁校验。
          </p>
        </div>
        <TextPipelineDemo />
      </section>

      <!-- 03 系统总体架构全景 -->
      <section id="sec-arch" class="arch-sec">
        <div class="sec-head">
          <span class="sec-eyebrow mono tone-indigo">SECTION 03 · SYSTEM TOPOLOGY</span>
          <h2>四层系统架构与子进程隔离</h2>
          <p class="muted">
            单机单仓库部署：FastAPI 同时托管 Web 客户端与 API 服务；重依赖的 TTS 与 ASR 模型隔离在独立子进程中，兼顾依赖干净与显存彻底回收。图中状态灯实时联动当前服务端运行态。
          </p>
        </div>
        <SystemArchDiagram :status="status" :mcp="mcp" :general="general" :live-error="liveError" />
      </section>

      <!-- 04 三层自动质检闭环 -->
      <section id="sec-qc" class="arch-sec">
        <div class="sec-head">
          <span class="sec-eyebrow mono tone-coral">SECTION 04 · QUALITY CONTROL</span>
          <h2>三层自动质检与换种子重试闭环</h2>
          <p class="muted">
            目标不是替代人耳，而是让创作者不必逐段全听：通过声学快筛、FunASR 拼音对齐回检与多音字风险标红三道防线，把人工试听集中到真正可疑的极少数片段。
          </p>
        </div>
        <QcFunnelDiagram :retry="general" />
      </section>

      <!-- 05 技术框架、数据模型与交付标准 -->
      <section id="sec-tech" class="arch-sec">
        <div class="sec-head">
          <span class="sec-eyebrow mono tone-plum">SECTION 05 · TECH STACK &amp; CONTRACTS</span>
          <h2>技术框架、数据持久化与交付标准</h2>
          <p class="muted">
            面向单机 GPU 工作站的务实选型：零多余中间件、类型契约单一真相源、核心模块可独立测试与替换。
          </p>
        </div>

        <!-- 5 维技术栈卡片矩阵 -->
        <div class="tech-grid">
          <article v-for="g in TECH_GROUPS" :key="g.id" class="card tech-card" :class="`tone-${g.tone}`">
            <div class="tech-head">
              <h3>{{ g.title }}</h3>
              <span class="small muted">{{ g.subtitle }}</span>
            </div>
            <ul class="tech-items">
              <li v-for="it in g.items" :key="it.name">
                <div class="tech-item-top">
                  <strong>{{ it.name }}</strong>
                  <span v-if="it.version" class="ver mono">{{ it.version }}</span>
                </div>
                <span class="small muted">{{ it.role }}</span>
              </li>
            </ul>
            <div class="rationale small">
              <span class="rat-label">选型考量</span>
              <span>{{ g.rationale }}</span>
            </div>
          </article>
        </div>

        <!-- 数据表速览 + 交付包目录树 -->
        <div class="contract-grid">
          <div class="card contract-card">
            <div class="row">
              <h3>SQLite 核心数据模型</h3>
              <span class="spacer" />
              <code class="small">backend/app/models/</code>
            </div>
            <div class="db-list">
              <div v-for="t in DB_TABLES" :key="t.name" class="db-row">
                <div class="db-name">
                  <code class="mono">{{ t.name }}</code>
                  <span class="small muted">{{ t.role }}</span>
                </div>
                <div class="db-fields small muted mono">{{ t.keyFields }}</div>
              </div>
            </div>
          </div>

          <div class="card contract-card">
            <div class="row">
              <h3>标准化交付包结构（<code>dubdesk.export v1</code>）</h3>
              <span class="spacer" />
              <code class="small">shared/export.schema.json</code>
            </div>
            <p class="small muted tree-lead">
              下游剪辑工程与课件视频工具只需读取此 ZIP 契约，完全解耦 DubDesk 内部数据库与接口。
            </p>
            <div class="tree-box">
              <div
                v-for="item in EXPORT_TREE"
                :key="item.path"
                class="tree-row"
                :style="{ paddingLeft: `${item.indent * 20}px` }"
              >
                <span class="tree-path mono" :class="{ dir: item.isDir }">
                  {{ item.indent > 0 ? '├─ ' : '' }}{{ item.path }}
                </span>
                <span class="small muted">{{ item.desc }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style>
/* 本页专属多色模块调色板与色调绑定（非 scoped：子组件也要用，且深色主题要能覆盖） */
.arch-page {
  --t-pine: #256353;
  --t-pine-soft: #e3f0eb;
  --t-pine-bd: #b5d5c9;
  --t-amber: #a85d08;
  --t-amber-soft: #fdf2df;
  --t-amber-bd: #ecd09e;
  --t-indigo: #365294;
  --t-indigo-soft: #e9effa;
  --t-indigo-bd: #bccbeb;
  --t-coral: #b34232;
  --t-coral-soft: #fcebe8;
  --t-coral-bd: #ebbcb4;
  --t-plum: #6d4c7d;
  --t-plum-soft: #f2ecf6;
  --t-plum-bd: #d4c3df;
}

:root[data-theme='dark'] .arch-page {
  --t-pine: #7fd4ba;
  --t-pine-soft: #172d27;
  --t-pine-bd: #2a5448;
  --t-amber: #f0bc68;
  --t-amber-soft: #2c2212;
  --t-amber-bd: #5a4420;
  --t-indigo: #8eb0f5;
  --t-indigo-soft: #192236;
  --t-indigo-bd: #30446b;
  --t-coral: #f29688;
  --t-coral-soft: #311a17;
  --t-coral-bd: #63332d;
  --t-plum: #c7a2dc;
  --t-plum-soft: #251c2c;
  --t-plum-bd: #4c3859;
}

/* 色调绑定：页面与各图组件共用，元素加 tone-xxx 类即可拿到 --tone-fg / --tone-soft / --tone-bd */
.arch-page .tone-pine { --tone-fg: var(--t-pine); --tone-soft: var(--t-pine-soft); --tone-bd: var(--t-pine-bd); }
.arch-page .tone-amber { --tone-fg: var(--t-amber); --tone-soft: var(--t-amber-soft); --tone-bd: var(--t-amber-bd); }
.arch-page .tone-indigo { --tone-fg: var(--t-indigo); --tone-soft: var(--t-indigo-soft); --tone-bd: var(--t-indigo-bd); }
.arch-page .tone-coral { --tone-fg: var(--t-coral); --tone-soft: var(--t-coral-soft); --tone-bd: var(--t-coral-bd); }
.arch-page .tone-plum { --tone-fg: var(--t-plum); --tone-soft: var(--t-plum-soft); --tone-bd: var(--t-plum-bd); }
</style>

<style scoped>

/* Hero */
.hero { display: flex; flex-direction: column; gap: 22px; margin-bottom: 24px; }
.hero-top { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.hero-top .lead { color: var(--muted); max-width: 680px; margin: 8px 0 0; }
.hero-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.principle-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
.principle-card {
  padding: 16px 18px; display: flex; flex-direction: column; gap: 6px;
  border-top: 2.5px solid var(--tone-fg);
}
.principle-card h3 { font-size: 14.5px; font-weight: 600; }
.principle-card p { margin: 0; line-height: 1.6; }
.p-num {
  font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}

/* 吸顶锚点栏 */
.sec-nav {
  position: sticky; top: 0; z-index: 15;
  display: flex; align-items: center; gap: 6px; overflow-x: auto; scrollbar-width: none;
  padding: 10px 0 12px; margin-bottom: 28px;
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--border);
}
.sec-pill {
  display: inline-flex; align-items: center; gap: 6px; white-space: nowrap;
  padding: 5px 13px; border-radius: 999px; border: 1px solid transparent;
  background: transparent; color: var(--muted); font-size: 13px; cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.sec-pill:hover { background: var(--surface-2); color: var(--text); }
.sec-pill.on { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.sec-num { font-size: 11px; opacity: 0.72; }

/* 章节容器 */
.sections { display: flex; flex-direction: column; gap: 56px; }
.arch-sec { display: flex; flex-direction: column; gap: 18px; scroll-margin-top: 72px; }
.sec-head { display: flex; flex-direction: column; gap: 6px; }
.sec-head h2 { font-size: 24px; }
.sec-head p { margin: 0; max-width: 760px; }
.sec-eyebrow {
  display: inline-flex; align-self: flex-start;
  font-size: 11px; font-weight: 600; letter-spacing: 0.08em;
  padding: 2px 10px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}

/* 技术栈矩阵 */
.tech-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; }
.tech-card {
  padding: 20px 22px; display: flex; flex-direction: column; gap: 12px;
  border-top: 3px solid var(--tone-fg);
}
.tech-head { display: flex; flex-direction: column; gap: 2px; }
.tech-head h3 { font-family: var(--font-serif); font-size: 18px; font-weight: 500; }
.tech-items { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 9px; }
.tech-items li { display: flex; flex-direction: column; gap: 2px; padding-bottom: 8px; border-bottom: 1px dashed var(--border); }
.tech-items li:last-child { border-bottom: none; padding-bottom: 0; }
.tech-item-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ver {
  font-size: 11px; padding: 0 6px; border-radius: 4px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.rationale {
  margin-top: auto; background: var(--surface-2); border-radius: var(--radius-s);
  padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; line-height: 1.55;
}
.rat-label { font-size: 11px; font-weight: 600; color: var(--tone-fg); letter-spacing: 0.04em; }

/* 数据库与交付契约双卡 */
.contract-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }
.contract-card { padding: 20px 22px; display: flex; flex-direction: column; gap: 12px; }
.contract-card h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }

.db-list { display: flex; flex-direction: column; gap: 8px; }
.db-row {
  padding: 8px 10px; background: var(--surface-2); border-radius: var(--radius-s);
  border: 1px solid var(--border); display: flex; flex-direction: column; gap: 3px;
}
.db-name { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.db-fields { font-size: 11.5px; word-break: break-word; }

.tree-lead { margin: -4px 0 0; }
.tree-box {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-s);
  padding: 12px 14px; display: flex; flex-direction: column; gap: 8px;
}
.tree-row { display: flex; flex-direction: column; gap: 2px; }
.tree-path { font-size: 13px; color: var(--text); }
.tree-path.dir { font-weight: 600; color: var(--t-pine); }

@media (max-width: 860px) {
  .sec-nav { top: var(--mobile-bar-h, 0px); }
  .arch-sec { scroll-margin-top: calc(var(--mobile-bar-h, 0px) + 56px); }
}

@media (max-width: 760px) {
  .sections { gap: 40px; }
  .tech-card, .contract-card { padding: 16px; }
}
</style>
