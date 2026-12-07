<script setup lang="ts">
import { computed, ref } from 'vue'
import type { GeneralSettings, McpSettings, SystemStatus } from '../../api/client'
import { ARCH_NODES, DEGRADATION_RULES, type ArchNodeSpec } from '../../data/architectureData'

const props = defineProps<{
  status: SystemStatus | null
  mcp: McpSettings | null
  general: GeneralSettings | null
  liveError?: string
}>()

const selectedId = ref<string>('queue')
const selectedNode = computed<ArchNodeSpec>(() => ARCH_NODES[selectedId.value] ?? ARCH_NODES.queue!)

interface LiveBadge {
  text: string
  state: 'ok' | 'warn' | 'off' | 'busy'
}

const defaultEngine = computed(() => props.status?.engines.find((e) => e.is_default) ?? props.status?.engines[0] ?? null)

const liveBadges = computed<Record<string, LiveBadge>>(() => {
  const s = props.status
  const m = props.mcp
  const g = props.general
  const out: Record<string, LiveBadge> = {
    web: { text: '当前会话在线', state: 'ok' },
  }
  if (m) {
    out.mcp = m.enabled
      ? { text: `已开启 · ${m.tools.length} 个工具`, state: 'ok' }
      : { text: '未开启', state: 'off' }
  }
  if (s) {
    out.api = { text: `v${s.version} 运行中`, state: 'ok' }
    out.queue = !s.worker_alive
      ? { text: '工作线程离线', state: 'warn' }
      : s.worker_busy
        ? { text: `生成中 · 排队 ${s.queue_size}`, state: 'busy' }
        : { text: `空闲 · 排队 ${s.queue_size}`, state: 'ok' }
    out.audioProc = s.ffmpeg
      ? { text: 'FFmpeg 就绪', state: 'ok' }
      : { text: '缺少 FFmpeg', state: 'warn' }

    const eng = defaultEngine.value
    if (eng) {
      out.tts = !eng.available
        ? { text: `${eng.name} 不可用`, state: 'warn' }
        : eng.loaded
          ? { text: `${eng.name} · 显存已加载`, state: 'ok' }
          : { text: `${eng.name} · 按需加载`, state: 'off' }
    }

    if (!s.asr.enabled) {
      out.asr = { text: '未启用回检', state: 'off' }
    } else if (!s.asr.available) {
      out.asr = { text: 'ASR 环境不可用', state: 'warn' }
    } else {
      out.asr = { text: s.asr.loaded ? '已加载 (CPU)' : '就绪 · 按需加载', state: 'ok' }
    }

    out.storage = {
      text: `可用 ${s.disk.free_gb} / ${s.disk.total_gb} GB`,
      state: s.disk.free_gb < 5 ? 'warn' : 'ok',
    }
    out.sqlite = {
      text: s.backup.interval_hours > 0 ? `自动备份 ${s.backup.interval_hours}h` : '手动备份',
      state: 'ok',
    }
  }
  if (g) {
    out.llm = g.llm_enabled
      ? { text: g.llm_model ? `已开启 · ${g.llm_model.slice(0, 14)}` : '已开启', state: 'ok' }
      : { text: '已关闭 · 纯规则模式', state: 'off' }
  }
  return out
})

interface NodeRect {
  id: string
  x: number
  y: number
  w: number
  h: number
}

const NODE_LAYOUT: NodeRect[] = [
  // Layer 1: 接入层
  { id: 'web', x: 112, y: 40, w: 280, h: 66 },
  { id: 'mcp', x: 568, y: 40, w: 280, h: 66 },
  // Layer 2: 服务编排层
  { id: 'api', x: 40, y: 184, w: 204, h: 74 },
  { id: 'textPipe', x: 264, y: 184, w: 204, h: 74 },
  { id: 'queue', x: 488, y: 184, w: 204, h: 74 },
  { id: 'audioProc', x: 712, y: 184, w: 208, h: 74 },
  // Layer 3: 隔离推理与外部能力
  { id: 'llm', x: 54, y: 334, w: 266, h: 72 },
  { id: 'tts', x: 347, y: 334, w: 266, h: 72 },
  { id: 'asr', x: 640, y: 334, w: 266, h: 72 },
  // Layer 4: 存储与交付层
  { id: 'sqlite', x: 54, y: 468, w: 266, h: 68 },
  { id: 'storage', x: 347, y: 468, w: 266, h: 68 },
  { id: 'exportPkg', x: 640, y: 468, w: 266, h: 68 },
]

type Side = 'top' | 'bottom' | 'left' | 'right'
/** 连接点：节点某一边上的位置，at 为沿该边的比例（0–1）；终点用 'align' 表示与起点对齐、直线连过去 */
interface Port {
  node: string
  side: Side
  at?: number | 'align'
}

interface EdgeSpec {
  id: string
  from: Port
  to: Port
  /** 走线通道：从起点出发交替的 y / x 坐标（起点在上下边时先取 y，在左右边时先取 x） */
  lanes?: number[]
  dashed?: boolean
  label?: string
}

interface Pt {
  x: number
  y: number
}

interface EdgeDef {
  id: string
  from: string
  to: string
  d: string
  dashed?: boolean
  label?: { text: string; x: number; y: number; w: number }
}

const NODE_BY_ID = Object.fromEntries(NODE_LAYOUT.map((n) => [n.id, n]))

function portPoint(p: Port, alignTo?: Pt): Pt {
  const n = NODE_BY_ID[p.node]!
  const t = p.at === 'align' || p.at === undefined ? 0.5 : p.at
  const ax = p.at === 'align' && alignTo ? alignTo.x : n.x + n.w * t
  const ay = p.at === 'align' && alignTo ? alignTo.y : n.y + n.h * t
  switch (p.side) {
    case 'top': return { x: ax, y: n.y }
    case 'bottom': return { x: ax, y: n.y + n.h }
    case 'left': return { x: n.x, y: ay }
    case 'right': return { x: n.x + n.w, y: ay }
  }
}

const isVertical = (side: Side) => side === 'top' || side === 'bottom'

/** 正交走线：起点 → 通道 → 对齐终点的拐角 → 终点；去掉重复点与共线的中间点 */
function routePoints(spec: EdgeSpec): Pt[] {
  const a = portPoint(spec.from)
  const b = portPoint(spec.to, a)
  const pts: Pt[] = [a]
  let vertical = isVertical(spec.from.side)
  for (const lane of spec.lanes ?? []) {
    const cur = pts[pts.length - 1]!
    pts.push(vertical ? { x: cur.x, y: lane } : { x: lane, y: cur.y })
    vertical = !vertical
  }
  const cur = pts[pts.length - 1]!
  pts.push(isVertical(spec.to.side) ? { x: b.x, y: cur.y } : { x: cur.x, y: b.y }, b)
  const out: Pt[] = []
  for (const p of pts) {
    const last = out[out.length - 1]
    if (last && Math.abs(last.x - p.x) < 0.01 && Math.abs(last.y - p.y) < 0.01) continue
    const prev = out[out.length - 2]
    if (prev && last && ((prev.x === last.x && last.x === p.x) || (prev.y === last.y && last.y === p.y))) out.pop()
    out.push(p)
  }
  return out
}

/** 标签胶囊宽度：中文按 10.5px、其他字符按 6.2px 估算 */
function labelWidth(text: string) {
  let w = 0
  for (const ch of text) w += /[\u3000-\u9fff\uff00-\uffef]/.test(ch) ? 10.5 : 6.2
  return Math.round(w + 18)
}

function buildEdge(spec: EdgeSpec): EdgeDef {
  const pts = routePoints(spec)
  const d = pts.map((p, i) => `${i ? 'L' : 'M'} ${p.x} ${p.y}`).join(' ')
  let label: EdgeDef['label']
  if (spec.label) {
    // 标签放在最长一段的中点
    let best = 0
    let bestLen = -1
    for (let i = 0; i + 1 < pts.length; i++) {
      const len = Math.abs(pts[i + 1]!.x - pts[i]!.x) + Math.abs(pts[i + 1]!.y - pts[i]!.y)
      if (len > bestLen) { best = i; bestLen = len }
    }
    const p = pts[best]!
    const q = pts[best + 1]!
    label = { text: spec.label, x: (p.x + q.x) / 2, y: (p.y + q.y) / 2, w: labelWidth(spec.label) }
  }
  return { id: spec.id, from: spec.from.node, to: spec.to.node, d, dashed: spec.dashed, label }
}

// 层间走线通道（落在相邻两层背景框之间的空隙里）
const LANE_1_2 = 134
const LANE_2_3 = 286
const LANE_2_3_LOW = 292
const LANE_3_4 = 426
const LEFT_GUTTER = 30
const RIGHT_GUTTER = 930
const MID_GUTTER = 626

const EDGE_SPECS: EdgeSpec[] = [
  { id: 'web-api', from: { node: 'web', side: 'bottom', at: 0.35 }, to: { node: 'api', side: 'top', at: 0.5 }, lanes: [LANE_1_2], label: 'HTTP · Cookie' },
  { id: 'mcp-api', from: { node: 'mcp', side: 'bottom', at: 0.29 }, to: { node: 'api', side: 'top', at: 0.71 }, lanes: [LANE_1_2], dashed: true, label: 'Streamable HTTP · Bearer' },
  { id: 'api-text', from: { node: 'api', side: 'right' }, to: { node: 'textPipe', side: 'left' } },
  { id: 'text-queue', from: { node: 'textPipe', side: 'right' }, to: { node: 'queue', side: 'left' } },
  { id: 'queue-audio', from: { node: 'queue', side: 'right' }, to: { node: 'audioProc', side: 'left' } },
  { id: 'text-llm', from: { node: 'textPipe', side: 'bottom', at: 0.35 }, to: { node: 'llm', side: 'top', at: 0.25 }, lanes: [LANE_2_3], dashed: true, label: '可选 · 脱敏调用' },
  { id: 'queue-tts', from: { node: 'queue', side: 'bottom', at: 0.16 }, to: { node: 'tts', side: 'top', at: 'align' }, label: '子进程 IPC' },
  { id: 'audio-asr', from: { node: 'audioProc', side: 'bottom', at: 0.5 }, to: { node: 'asr', side: 'top', at: 0.5 }, lanes: [LANE_2_3], label: '回检子进程' },
  { id: 'api-db', from: { node: 'api', side: 'bottom', at: 0.3 }, to: { node: 'sqlite', side: 'left' }, lanes: [LANE_2_3_LOW, LEFT_GUTTER] },
  { id: 'audio-storage', from: { node: 'audioProc', side: 'bottom', at: 0.21 }, to: { node: 'storage', side: 'top' }, lanes: [LANE_2_3_LOW, MID_GUTTER, LANE_3_4] },
  { id: 'audio-export', from: { node: 'audioProc', side: 'bottom', at: 0.78 }, to: { node: 'exportPkg', side: 'right' }, lanes: [LANE_2_3_LOW, RIGHT_GUTTER] },
]

const EDGES: EdgeDef[] = EDGE_SPECS.map(buildEdge)

interface LayerBand {
  id: string
  cls: string
  y: number
  h: number
  label: string
  labelX: number
  labelW: number
}

const LAYER_BANDS: LayerBand[] = [
  { id: 'l1', cls: 'band-pine', y: 12, h: 108, label: '01 · 接入层 CLIENT', labelX: 28, labelW: 146 },
  { id: 'l2', cls: 'band-indigo', y: 152, h: 118, label: '02 · 服务编排层 FASTAPI（同源托管 · 线程解耦）', labelX: 264, labelW: 298 },
  { id: 'l3', cls: 'band-coral', y: 302, h: 116, label: '03 · 隔离推理与外部能力（子进程 · 空闲释放显存）', labelX: 156, labelW: 312 },
  { id: 'l4', cls: 'band-plum', y: 440, h: 108, label: '04 · 持久化与标准交付 PERSISTENCE & EXPORT', labelX: 28, labelW: 292 },
]

function isEdgeActive(e: EdgeDef) {
  return e.from === selectedId.value || e.to === selectedId.value
}

const gpuSummary = computed(() => {
  const g = props.status?.gpu?.[0]
  if (!g) return null
  const used = ((g.memory_used_mb ?? 0) / 1024).toFixed(1)
  const total = ((g.memory_total_mb ?? 0) / 1024).toFixed(1)
  return `${g.name} · 显存 ${used}/${total} GB`
})
</script>

<template>
  <div class="arch-wrap stack">
    <div class="card arch-card">
      <!-- 顶部实时连接态指示栏 -->
      <div class="arch-bar">
        <div class="row">
          <span class="small muted">点击图中任意模块查看职责与代码定位</span>
          <span v-if="gpuSummary" class="badge info plain mono">{{ gpuSummary }}</span>
        </div>
        <div class="row small">
          <template v-if="status">
            <span class="live-pill ok"><i class="dot" />实时状态已联动</span>
          </template>
          <template v-else-if="liveError">
            <span class="live-pill off" :title="liveError"><i class="dot" />离线静态视图</span>
          </template>
          <template v-else>
            <span class="live-pill off"><i class="dot" />正在读取运行态…</span>
          </template>
        </div>
      </div>

      <!-- 四层架构全景 SVG -->
      <div class="svg-scroll">
        <svg
          class="arch-svg"
          viewBox="0 0 960 560"
          role="group"
          aria-label="DubDesk 四层系统架构图：接入层、服务编排层、隔离推理层与存储交付层"
        >
          <defs>
            <marker id="arch-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--border-strong)" />
            </marker>
            <marker id="arch-arrow-on" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--accent)" />
            </marker>
          </defs>

          <!-- 1. 四层背景分区框 -->
          <g v-for="band in LAYER_BANDS" :key="band.id" class="layer-band" :class="band.cls">
            <rect x="16" :y="band.y" width="928" :height="band.h" rx="12" class="band-rect" />
          </g>

          <!-- 2. 连线路径 -->
          <g>
            <path
              v-for="edge in EDGES"
              :key="edge.id"
              :d="edge.d"
              fill="none"
              class="arch-edge"
              :class="{ active: isEdgeActive(edge), dashed: edge.dashed }"
              :marker-end="isEdgeActive(edge) ? 'url(#arch-arrow-on)' : 'url(#arch-arrow)'"
            />
          </g>

          <!-- 3. 连线标签胶囊（带背景遮罩，不与线条打架） -->
          <g>
            <g v-for="edge in EDGES" :key="'lbl-' + edge.id">
              <template v-if="edge.label">
                <rect
                  :x="edge.label.x - edge.label.w / 2"
                  :y="edge.label.y - 9"
                  :width="edge.label.w"
                  height="18"
                  rx="9"
                  class="edge-pill"
                  :class="{ active: isEdgeActive(edge) }"
                />
                <text
                  :x="edge.label.x"
                  :y="edge.label.y + 3.5"
                  text-anchor="middle"
                  class="edge-label"
                  :class="{ active: isEdgeActive(edge) }"
                >
                  {{ edge.label.text }}
                </text>
              </template>
            </g>
          </g>

          <!-- 4. 分层标题胶囊（位于连线上层，确保清晰零遮挡） -->
          <g v-for="band in LAYER_BANDS" :key="'t-' + band.id" class="layer-band" :class="band.cls">
            <rect :x="band.labelX" :y="band.y + 7" :width="band.labelW" height="19" rx="6" class="band-pill" />
            <text :x="band.labelX + 8" :y="band.y + 20" class="band-label">{{ band.label }}</text>
          </g>

          <!-- 12 个交互模块节点 -->
          <g
            v-for="rect in NODE_LAYOUT"
            :key="rect.id"
            class="arch-node"
            :class="[`tone-${ARCH_NODES[rect.id]!.tone}`, { active: selectedId === rect.id }]"
            :transform="`translate(${rect.x}, ${rect.y})`"
            role="button"
            tabindex="0"
            :aria-pressed="selectedId === rect.id"
            :aria-label="`${ARCH_NODES[rect.id]!.title}（${ARCH_NODES[rect.id]!.subtitle}）${liveBadges[rect.id] ? '：' + liveBadges[rect.id]!.text : ''}`"
            @click="selectedId = rect.id"
            @keydown.enter.prevent="selectedId = rect.id"
            @keydown.space.prevent="selectedId = rect.id"
          >
            <rect :width="rect.w" :height="rect.h" rx="10" class="anode-box" />
            <!-- 左侧色条 -->
            <rect x="0" y="8" width="4" :height="rect.h - 16" rx="2" class="anode-bar" />

            <!-- 标题与副标题 -->
            <text x="14" y="24" class="anode-title">{{ ARCH_NODES[rect.id]!.title }}</text>
            <text x="14" y="42" class="anode-sub">{{ ARCH_NODES[rect.id]!.subtitle }}</text>

            <!-- 实时状态指示（联动后端） -->
            <g v-if="liveBadges[rect.id]" :transform="`translate(14, ${rect.h - 14})`">
              <circle cx="4" cy="-3.5" r="3.5" :class="['st-dot', `st-${liveBadges[rect.id]!.state}`]" />
              <text x="13" y="0" class="anode-live">{{ liveBadges[rect.id]!.text }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- 节点详情检查器 -->
      <div class="inspector" :class="`tone-${selectedNode.tone}`">
        <div class="inspector-head">
          <div>
            <div class="row">
              <span class="ins-layer">{{ selectedNode.layerLabel }}</span>
              <span
                v-if="liveBadges[selectedNode.id]"
                class="ins-live"
                :class="`st-${liveBadges[selectedNode.id]!.state}`"
              >
                {{ liveBadges[selectedNode.id]!.text }}
              </span>
            </div>
            <h3>{{ selectedNode.title }} <span class="muted small mono">{{ selectedNode.subtitle }}</span></h3>
          </div>
          <router-link
            v-if="selectedNode.routeTo"
            :to="{ name: selectedNode.routeTo.name, query: selectedNode.routeTo.query }"
            class="btn small"
          >
            {{ selectedNode.routeTo.label }} →
          </router-link>
        </div>

        <p class="ins-summary">{{ selectedNode.summary }}</p>

        <ul class="ins-list">
          <li v-for="(d, i) in selectedNode.details" :key="i">{{ d }}</li>
        </ul>

        <div class="ins-foot small muted">
          代码位置：<code>{{ selectedNode.codePath }}</code>
        </div>
      </div>
    </div>

    <!-- 引擎能力表与自动降级规则 -->
    <div class="card deg-card">
      <div class="row">
        <h3>模型无关设计：引擎能力表（<code>EngineCapabilities</code>）与自动降级</h3>
        <span class="spacer" />
        <span class="small muted">由 <code>services/generation</code> 统一兜底，前端按能力表自动置灰</span>
      </div>
      <div class="table-wrap">
        <table class="deg-table">
          <thead>
            <tr>
              <th>语音控制项</th>
              <th>引擎原生不支持时的降级策略</th>
              <th>实际效果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in DEGRADATION_RULES" :key="r.capability">
              <td><strong>{{ r.capability }}</strong></td>
              <td>{{ r.fallback }}</td>
              <td class="muted">{{ r.effect }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.arch-card { padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
.arch-bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

.live-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px; border-radius: 999px;
  font-size: 12px; border: 1px solid var(--border); background: var(--surface-2); color: var(--muted);
}
.live-pill .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--faint); display: inline-block; }
.live-pill.ok { background: var(--ok-soft); border-color: transparent; color: var(--ok); }
.live-pill.ok .dot { background: var(--ok); }

.svg-scroll { width: 100%; overflow-x: auto; }
.arch-svg { width: 100%; min-width: 760px; height: auto; display: block; }

.band-rect { fill: var(--band-bg); stroke: var(--band-bd); stroke-width: 1; stroke-dasharray: 4 3; }
.band-pill { fill: var(--surface); stroke: var(--band-bd); stroke-width: 0.9; }
.band-label { font-family: var(--font-mono); font-size: 10.5px; font-weight: 600; fill: var(--band-fg); letter-spacing: 0.03em; }
.band-pine { --band-bg: color-mix(in srgb, var(--t-pine-soft) 55%, transparent); --band-bd: var(--t-pine-bd); --band-fg: var(--t-pine); }
.band-indigo { --band-bg: color-mix(in srgb, var(--t-indigo-soft) 50%, transparent); --band-bd: var(--t-indigo-bd); --band-fg: var(--t-indigo); }
.band-coral { --band-bg: color-mix(in srgb, var(--t-coral-soft) 45%, transparent); --band-bd: var(--t-coral-bd); --band-fg: var(--t-coral); }
.band-plum { --band-bg: color-mix(in srgb, var(--t-plum-soft) 45%, transparent); --band-bd: var(--t-plum-bd); --band-fg: var(--t-plum); }

.arch-edge { stroke: var(--border-strong); stroke-width: 1.5; transition: stroke 0.2s, stroke-width 0.2s; }
.arch-edge.dashed { stroke-dasharray: 5 4; }
.arch-edge.active { stroke: var(--accent); stroke-width: 2.2; stroke-dasharray: 6 4; animation: arch-flow 1.3s linear infinite; }
@keyframes arch-flow { to { stroke-dashoffset: -20; } }

.edge-pill { fill: var(--surface); stroke: var(--border); stroke-width: 1; }
.edge-pill.active { fill: var(--accent-soft); stroke: var(--accent); }
.edge-label { font-size: 10.2px; fill: var(--muted); }
.edge-label.active { fill: var(--accent); font-weight: 600; }

.arch-node { cursor: pointer; outline: none; }
.anode-box { fill: var(--surface); stroke: var(--border-strong); stroke-width: 1.2; transition: fill 0.2s, stroke 0.2s; }
.arch-node:hover .anode-box { fill: var(--tone-soft); stroke: var(--tone-bd); }
.arch-node.active .anode-box { fill: var(--tone-soft); stroke: var(--tone-fg); stroke-width: 2; }
/* 键盘焦点：放在选中态之后，保证选中的节点获得焦点时也能看出来 */
.arch-node:focus-visible .anode-box { stroke: var(--accent); stroke-width: 2.5; stroke-dasharray: 5 3; }
.anode-bar { fill: var(--tone-fg); opacity: 0.75; }
.arch-node.active .anode-bar { opacity: 1; }
.anode-title { font-size: 13px; font-weight: 600; fill: var(--text); }
.anode-sub { font-size: 11px; fill: var(--muted); }
.anode-live { font-family: var(--font-mono); font-size: 10.2px; fill: var(--muted); }

.st-dot.st-ok { fill: var(--ok); }
.st-dot.st-warn { fill: var(--warn); }
.st-dot.st-busy { fill: var(--t-indigo); }
.st-dot.st-off { fill: var(--faint); }

/* 详情检查器 */
.inspector {
  background: var(--surface-2); border: 1px solid var(--border); border-left: 3px solid var(--tone-fg);
  border-radius: var(--radius-s); padding: 18px 20px; display: flex; flex-direction: column; gap: 10px;
}
.inspector-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.inspector-head h3 { font-family: var(--font-serif); font-size: 18px; font-weight: 500; margin-top: 6px; }
.ins-layer {
  font-size: 11.5px; font-weight: 600; padding: 1px 8px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.ins-live {
  font-size: 11.5px; font-family: var(--font-mono); padding: 1px 8px; border-radius: 999px;
  background: var(--surface); border: 1px solid var(--border); color: var(--muted);
}
.ins-live.st-ok { background: var(--ok-soft); border-color: transparent; color: var(--ok); }
.ins-live.st-warn { background: var(--warn-soft); border-color: transparent; color: var(--warn); }
.ins-live.st-busy { background: var(--t-indigo-soft); border-color: transparent; color: var(--t-indigo); }
.ins-summary { margin: 0; font-size: 14px; color: var(--text); }
.ins-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; font-size: 13.5px; }
.ins-foot { padding-top: 6px; border-top: 1px dashed var(--border); }

/* 降级对照表 */
.deg-card { padding: 18px 22px; display: flex; flex-direction: column; gap: 10px; }
.deg-table { min-width: 560px; font-size: 13.5px; }

@media (max-width: 760px) {
  .arch-card, .deg-card { padding: 16px; }
}
</style>
