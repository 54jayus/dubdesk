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
    web: { text: '已连接', state: 'ok' },
  }
  if (m) {
    out.mcp = m.enabled
      ? { text: `已开启，${m.tools.length} 个工具`, state: 'ok' }
      : { text: '未开启', state: 'off' }
  }
  if (s) {
    out.api = { text: `运行中，版本 ${s.version}`, state: 'ok' }
    out.queue = !s.worker_alive
      ? { text: '工作线程没有运行', state: 'warn' }
      : s.worker_busy
        ? { text: `生成中，排队 ${s.queue_size}`, state: 'busy' }
        : { text: `空闲，排队 ${s.queue_size}`, state: 'ok' }
    out.audioProc = s.ffmpeg
      ? { text: 'FFmpeg 可用', state: 'ok' }
      : { text: '缺少 FFmpeg', state: 'warn' }

    const eng = defaultEngine.value
    if (eng) {
      out.tts = !eng.available
        ? { text: `${eng.name} 不可用`, state: 'warn' }
        : eng.loaded
          ? { text: `${eng.name}，已加载`, state: 'ok' }
          : { text: `${eng.name}，用时加载`, state: 'off' }
    }

    if (!s.asr.enabled) {
      out.asr = { text: '没有启用', state: 'off' }
    } else if (!s.asr.available) {
      out.asr = { text: '环境不可用', state: 'warn' }
    } else {
      out.asr = { text: s.asr.loaded ? '已加载（CPU）' : '可用，用时加载', state: 'ok' }
    }

    out.storage = {
      text: `剩余 ${s.disk.free_gb} / ${s.disk.total_gb} GB`,
      state: s.disk.free_gb < 5 ? 'warn' : 'ok',
    }
    out.sqlite = {
      text: s.backup.interval_hours > 0 ? `每 ${s.backup.interval_hours} 小时自动备份` : '只手动备份',
      state: 'ok',
    }
  }
  if (g) {
    out.llm = g.llm_enabled
      ? { text: g.llm_model ? `已开启，${g.llm_model.slice(0, 16)}` : '已开启', state: 'ok' }
      : { text: '已关闭，只用规则', state: 'off' }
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
  // 使用方
  { id: 'web', x: 112, y: 40, w: 280, h: 66 },
  { id: 'mcp', x: 568, y: 40, w: 280, h: 66 },
  // 服务
  { id: 'api', x: 40, y: 184, w: 204, h: 74 },
  { id: 'textPipe', x: 264, y: 184, w: 204, h: 74 },
  { id: 'queue', x: 488, y: 184, w: 204, h: 74 },
  { id: 'audioProc', x: 712, y: 184, w: 208, h: 74 },
  // 模型
  { id: 'llm', x: 54, y: 334, w: 266, h: 72 },
  { id: 'tts', x: 347, y: 334, w: 266, h: 72 },
  { id: 'asr', x: 640, y: 334, w: 266, h: 72 },
  // 存储与交付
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
  label?: { text: string; x: number; y: number }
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
    label = { text: spec.label, x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 }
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
  { id: 'text-llm', from: { node: 'textPipe', side: 'bottom', at: 0.35 }, to: { node: 'llm', side: 'top', at: 0.25 }, lanes: [LANE_2_3], dashed: true, label: '可选，先脱敏' },
  { id: 'queue-tts', from: { node: 'queue', side: 'bottom', at: 0.16 }, to: { node: 'tts', side: 'top', at: 'align' }, label: '子进程' },
  { id: 'audio-asr', from: { node: 'audioProc', side: 'bottom', at: 0.5 }, to: { node: 'asr', side: 'top', at: 0.5 }, lanes: [LANE_2_3], label: '子进程' },
  { id: 'api-db', from: { node: 'api', side: 'bottom', at: 0.3 }, to: { node: 'sqlite', side: 'left' }, lanes: [LANE_2_3_LOW, LEFT_GUTTER] },
  { id: 'audio-storage', from: { node: 'audioProc', side: 'bottom', at: 0.21 }, to: { node: 'storage', side: 'top' }, lanes: [LANE_2_3_LOW, MID_GUTTER, LANE_3_4] },
  { id: 'audio-export', from: { node: 'audioProc', side: 'bottom', at: 0.78 }, to: { node: 'exportPkg', side: 'right' }, lanes: [LANE_2_3_LOW, RIGHT_GUTTER] },
]

const EDGES: EdgeDef[] = EDGE_SPECS.map(buildEdge)

interface LayerBand {
  id: string
  y: number
  h: number
  label: string
  /** 标签横坐标：避开从左侧经过的连线 */
  labelX: number
}

const LAYER_BANDS: LayerBand[] = [
  { id: 'l1', y: 12, h: 108, label: '使用方', labelX: 32 },
  { id: 'l2', y: 152, h: 118, label: '服务 · FastAPI，一个进程', labelX: 264 },
  { id: 'l3', y: 302, h: 116, label: '模型 · 各自的子进程，空闲时卸载', labelX: 156 },
  { id: 'l4', y: 440, h: 108, label: '存储与交付', labelX: 54 },
]

function isEdgeActive(e: EdgeDef) {
  return e.from === selectedId.value || e.to === selectedId.value
}

const gpuSummary = computed(() => {
  const g = props.status?.gpu?.[0]
  if (!g) return null
  const used = ((g.memory_used_mb ?? 0) / 1024).toFixed(1)
  const total = ((g.memory_total_mb ?? 0) / 1024).toFixed(1)
  return `${g.name}，显存 ${used} / ${total} GB`
})
</script>

<template>
  <div class="arch stack">
    <div class="card arch-card">
      <div class="arch-bar small muted">
        <span>点图中的模块，下面会显示它做什么、代码在哪里。</span>
        <span v-if="status">{{ gpuSummary ?? '没有检测到显卡' }}</span>
        <span v-else-if="liveError" :title="liveError">读取不到运行状态，下面只显示说明</span>
        <span v-else>正在读取运行状态…</span>
      </div>

      <div class="svg-scroll">
        <svg class="arch-svg" viewBox="0 0 960 560" role="group" aria-label="系统结构图：使用方、服务、模型、存储与交付四层">
          <defs>
            <marker id="arch-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--border-strong)" />
            </marker>
            <marker id="arch-arrow-on" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--ink)" />
            </marker>
          </defs>

          <rect
            v-for="band in LAYER_BANDS"
            :key="band.id"
            x="16"
            :y="band.y"
            width="928"
            :height="band.h"
            rx="10"
            class="band"
          />

          <path
            v-for="edge in EDGES"
            :key="edge.id"
            :d="edge.d"
            fill="none"
            class="edge"
            :class="{ on: isEdgeActive(edge), dashed: edge.dashed }"
            :marker-end="isEdgeActive(edge) ? 'url(#arch-arrow-on)' : 'url(#arch-arrow)'"
          />

          <!-- 连线和分层的文字画在线上面，用底色描边当衬底 -->
          <template v-for="edge in EDGES" :key="'l-' + edge.id">
            <text
              v-if="edge.label"
              :x="edge.label.x"
              :y="edge.label.y + 3.5"
              text-anchor="middle"
              class="edge-label"
              :class="{ on: isEdgeActive(edge) }"
            >
              {{ edge.label.text }}
            </text>
          </template>
          <text v-for="band in LAYER_BANDS" :key="'t-' + band.id" :x="band.labelX" :y="band.y + 20" class="band-label">
            {{ band.label }}
          </text>

          <g
            v-for="rect in NODE_LAYOUT"
            :key="rect.id"
            class="node"
            :class="{ on: selectedId === rect.id }"
            :transform="`translate(${rect.x}, ${rect.y})`"
            role="button"
            tabindex="0"
            :aria-pressed="selectedId === rect.id"
            :aria-label="`${ARCH_NODES[rect.id]!.title}（${ARCH_NODES[rect.id]!.subtitle}）${liveBadges[rect.id] ? '：' + liveBadges[rect.id]!.text : ''}`"
            @click="selectedId = rect.id"
            @keydown.enter.prevent="selectedId = rect.id"
            @keydown.space.prevent="selectedId = rect.id"
          >
            <rect :width="rect.w" :height="rect.h" rx="8" class="node-box" />
            <text x="14" y="25" class="node-title">{{ ARCH_NODES[rect.id]!.title }}</text>
            <text x="14" y="44" class="node-sub">{{ ARCH_NODES[rect.id]!.subtitle }}</text>
            <g v-if="liveBadges[rect.id]" :transform="`translate(14, ${rect.h - 13})`">
              <circle cx="3" cy="-3.5" r="3" :class="['dot', `st-${liveBadges[rect.id]!.state}`]" />
              <text x="11" y="0" class="node-live">{{ liveBadges[rect.id]!.text }}</text>
            </g>
          </g>
        </svg>
      </div>

      <div class="inspector">
        <div class="ins-head">
          <div>
            <div class="small muted">{{ selectedNode.layerLabel }}</div>
            <h3>{{ selectedNode.title }}</h3>
          </div>
          <span v-if="liveBadges[selectedNode.id]" class="ins-live small" :class="`st-${liveBadges[selectedNode.id]!.state}`">
            {{ liveBadges[selectedNode.id]!.text }}
          </span>
        </div>
        <p>{{ selectedNode.summary }}</p>
        <ul class="points">
          <li v-for="(d, i) in selectedNode.details" :key="i">{{ d }}</li>
        </ul>
        <div class="ins-foot small muted">
          <code>{{ selectedNode.codePath }}</code>
          <router-link v-if="selectedNode.routeTo" :to="{ name: selectedNode.routeTo.name, query: selectedNode.routeTo.query }">
            {{ selectedNode.routeTo.label }} →
          </router-link>
        </div>
      </div>
    </div>

    <div class="card deg-card">
      <h3>引擎不支持某项控制时怎么办</h3>
      <p class="small muted">每个引擎声明自己支持什么（<code>EngineCapabilities</code>）。不支持的，由 <code>services/generation</code> 用下面的办法补上；编辑页上对应的选项会提示。</p>
      <div class="table-wrap">
        <table class="deg-table">
          <thead>
            <tr><th>控制项</th><th>替代做法</th><th>效果</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in DEGRADATION_RULES" :key="r.capability">
              <td>{{ r.capability }}</td>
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
.arch-bar { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

.svg-scroll { width: 100%; overflow-x: auto; }
.arch-svg { width: 100%; min-width: 640px; height: auto; display: block; }

.band { fill: none; stroke: var(--border); stroke-dasharray: 4 4; }
.band-label, .edge-label {
  font-size: 12px; fill: var(--faint);
  paint-order: stroke; stroke: var(--surface); stroke-width: 5px; stroke-linejoin: round;
}
.edge-label.on { fill: var(--text); }

.edge { stroke: var(--border-strong); stroke-width: 1.2; transition: stroke 0.15s; }
.edge.dashed { stroke-dasharray: 4 3; }
.edge.on { stroke: var(--ink); stroke-width: 1.5; }

.node { cursor: pointer; outline: none; }
.node-box { fill: var(--surface); stroke: var(--border-strong); stroke-width: 1; transition: stroke 0.15s, fill 0.15s; }
.node:hover .node-box { fill: var(--surface-2); }
.node.on .node-box { stroke: var(--ink); stroke-width: 1.5; }
.node:focus-visible .node-box { stroke: var(--accent); stroke-width: 2; }
.node-title { font-size: 15px; font-weight: 600; fill: var(--text); }
.node-sub { font-size: 12.5px; fill: var(--muted); }
.node-live { font-size: 12px; fill: var(--muted); }

/* 只有运行状态用颜色 */
.dot.st-ok { fill: var(--ok); }
.dot.st-warn { fill: var(--warn); }
.dot.st-busy { fill: var(--accent); }
.dot.st-off { fill: var(--faint); }

.inspector { border-top: 1px solid var(--border); padding-top: 18px; display: flex; flex-direction: column; gap: 10px; }
.ins-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.ins-head h3 { font-family: var(--font-serif); font-size: 18px; font-weight: 500; margin-top: 2px; }
.ins-live { color: var(--muted); }
.ins-live.st-ok { color: var(--ok); }
.ins-live.st-warn { color: var(--warn); }
.ins-live.st-busy { color: var(--accent); }
.inspector p { margin: 0; }
.points { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 6px; }
.points li::marker { color: var(--faint); }
.ins-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

.deg-card { padding: 20px 24px; display: flex; flex-direction: column; gap: 8px; }
.deg-card h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }
.deg-card p { margin: 0 0 4px; }
.deg-table { min-width: 520px; font-size: 13.5px; }

@media (max-width: 760px) {
  .arch-card, .deg-card { padding: 16px; }
}
</style>
