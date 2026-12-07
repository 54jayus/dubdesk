<script setup lang="ts">
import { computed, ref } from 'vue'
import { ENTRY_MODES, WORKFLOW_STEPS, type WorkflowStep } from '../../data/architectureData'

const activeId = ref<string>(WORKFLOW_STEPS[0]!.id)
const activeStep = computed<WorkflowStep>(
  () => WORKFLOW_STEPS.find((s) => s.id === activeId.value) ?? WORKFLOW_STEPS[0]!,
)
const activeIndex = computed(() => WORKFLOW_STEPS.findIndex((s) => s.id === activeStep.value.id))

function stepPrev() {
  const i = (activeIndex.value - 1 + WORKFLOW_STEPS.length) % WORKFLOW_STEPS.length
  activeId.value = WORKFLOW_STEPS[i]!.id
}

function stepNext() {
  const i = (activeIndex.value + 1) % WORKFLOW_STEPS.length
  activeId.value = WORKFLOW_STEPS[i]!.id
}

// 6 节点在 SVG viewBox (0 0 960 156) 中的水平中心
const NODE_XS = [80, 240, 400, 560, 720, 880]
</script>

<template>
  <div class="wf-wrap stack">
    <!-- 交互式 6 步配音流水线 SVG 图 -->
    <div class="card diagram-card">
      <div class="diagram-bar">
        <span class="small muted">点击任意环节查看输入输出与核心机制</span>
        <div class="row">
          <button type="button" class="btn small ghost" aria-label="上一步" @click="stepPrev">← 上一步</button>
          <span class="mono small muted">{{ activeIndex + 1 }} / {{ WORKFLOW_STEPS.length }}</span>
          <button type="button" class="btn small ghost" aria-label="下一步" @click="stepNext">下一步 →</button>
        </div>
      </div>

      <div class="svg-scroll">
        <svg
          class="wf-svg"
          viewBox="0 0 960 170"
          role="group"
          aria-label="DubDesk 端到端配音工作流：文稿分页、文本预处理、片段校对、本地合成、三层质检、试听交付"
        >
          <defs>
            <marker id="wf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--border-strong)" />
            </marker>
            <marker id="wf-arrow-on" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--accent)" />
            </marker>
          </defs>

          <!-- 底部返回重试虚线（质检 -> 本地合成） -->
          <path
            d="M 720 126 C 720 156, 560 156, 560 126"
            fill="none"
            class="retry-arc"
            :class="{ on: activeId === 'qc' || activeId === 'synthesize' }"
            stroke-dasharray="4 4"
          />
          <text
            x="640"
            y="160"
            text-anchor="middle"
            class="arc-label"
            :class="{ on: activeId === 'qc' || activeId === 'synthesize' }"
          >
            回检未通过 · 换 Seed 自动重试 (≤3)
          </text>

          <!-- 主连接线 -->
          <g v-for="idx in 5" :key="'edge-' + idx">
            <line
              :x1="NODE_XS[idx - 1]! + 58"
              y1="72"
              :x2="NODE_XS[idx]! - 62"
              y2="72"
              class="wf-edge"
              :class="{ done: idx - 1 < activeIndex, active: idx - 1 === activeIndex }"
              :marker-end="idx - 1 <= activeIndex ? 'url(#wf-arrow-on)' : 'url(#wf-arrow)'"
            />
          </g>

          <!-- 6 个可点击步骤节点 -->
          <g
            v-for="(step, idx) in WORKFLOW_STEPS"
            :key="step.id"
            class="wf-node"
            :class="[`tone-${step.tone}`, { active: step.id === activeId }]"
            :transform="`translate(${NODE_XS[idx]}, 72)`"
            role="button"
            tabindex="0"
            :aria-pressed="step.id === activeId"
            :aria-label="`第 ${step.num} 步：${step.short}`"
            @click="activeId = step.id"
            @keydown.enter.prevent="activeId = step.id"
            @keydown.space.prevent="activeId = step.id"
          >
            <!-- 选中外光环 -->
            <rect v-if="step.id === activeId" x="-63" y="-53" width="126" height="106" rx="16" class="node-halo" />
            <!-- 主卡片 -->
            <rect x="-58" y="-48" width="116" height="96" rx="12" class="node-box" />
            <!-- 顶部序号角标 -->
            <rect x="-46" y="-38" width="28" height="18" rx="9" class="node-pill" />
            <text x="-32" y="-25.5" text-anchor="middle" class="node-num">{{ step.num }}</text>

            <!-- 简笔图标（居中偏上） -->
            <g transform="translate(26, -29)" class="node-icon" fill="none" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <!-- 01 文稿 -->
              <template v-if="step.id === 'ingest'">
                <rect x="-8" y="-9" width="16" height="18" rx="2" />
                <line x1="-4" y1="-3" x2="4" y2="-3" />
                <line x1="-4" y1="2" x2="4" y2="2" />
              </template>
              <!-- 02 文本流水线 -->
              <template v-else-if="step.id === 'preprocess'">
                <path d="M-9,-6 L9,-6 L3,1 L3,8 L-3,6 L-3,1 Z" />
              </template>
              <!-- 03 校对 -->
              <template v-else-if="step.id === 'proofread'">
                <path d="M-7,7 L-7,3 L4,-8 L8,-4 L-3,7 Z" />
                <line x1="2" y1="-6" x2="6" y2="-2" />
              </template>
              <!-- 04 GPU 声波合成 -->
              <template v-else-if="step.id === 'synthesize'">
                <line x1="-8" y1="-2" x2="-8" y2="2" />
                <line x1="-4" y1="-6" x2="-4" y2="6" />
                <line x1="0" y1="-9" x2="0" y2="9" />
                <line x1="4" y1="-5" x2="4" y2="5" />
                <line x1="8" y1="-2" x2="8" y2="2" />
              </template>
              <!-- 05 质检盾牌 -->
              <template v-else-if="step.id === 'qc'">
                <path d="M0,-9 L8,-5 L8,1 C8,6 4,9 0,10 C-4,9 -8,6 -8,1 L-8,-5 Z" />
                <path d="M-3.5,0.5 L-1,3 L4,-2.5" />
              </template>
              <!-- 06 交付包 -->
              <template v-else>
                <path d="M-8,-3 L0,-8 L8,-3 L8,6 L0,10 L-8,6 Z" />
                <path d="M-8,-3 L0,1 L8,-3 M0,1 L0,10" />
              </template>
            </g>

            <!-- 标题与微标签 -->
            <text x="0" y="10" text-anchor="middle" class="node-title">{{ step.short }}</text>
            <text x="0" y="30" text-anchor="middle" class="node-sub">
              {{ step.id === 'ingest' ? '按页结构' : step.id === 'preprocess' ? '词典·规则·LLM' : step.id === 'proofread' ? '多音字锁定' : step.id === 'synthesize' ? '缓存·多版本' : step.id === 'qc' ? 'ASR·风险标红' : 'WAV·时间轴' }}
            </text>
          </g>
        </svg>
      </div>

      <!-- 选中步骤详情卡 -->
      <div class="step-detail" :class="`tone-${activeStep.tone}`">
        <div class="detail-head">
          <div>
            <div class="row">
              <span class="step-tag mono">STEP {{ activeStep.num }}</span>
              <span class="small muted">{{ activeStep.subtitle }}</span>
            </div>
            <h3 class="detail-title">{{ activeStep.title }}</h3>
          </div>
          <router-link
            v-if="activeStep.routeTo"
            :to="{ name: activeStep.routeTo.name, query: activeStep.routeTo.query }"
            class="btn small"
          >
            {{ activeStep.routeTo.label }} →
          </router-link>
        </div>

        <div class="io-strip">
          <div class="io-box">
            <span class="io-label">输入</span>
            <span class="io-val">{{ activeStep.input }}</span>
          </div>
          <span class="io-arrow" aria-hidden="true">→</span>
          <div class="io-box">
            <span class="io-label">产出</span>
            <span class="io-val">{{ activeStep.output }}</span>
          </div>
        </div>

        <ul class="detail-list">
          <li v-for="(h, i) in activeStep.highlights" :key="i">{{ h }}</li>
        </ul>

        <div class="detail-foot small muted">
          核心实现：<code>{{ activeStep.codePath }}</code>
        </div>
      </div>
    </div>

    <!-- 双入口协作模式对比 -->
    <div class="entry-grid">
      <article v-for="entry in ENTRY_MODES" :key="entry.id" class="card entry-card" :class="`tone-${entry.tone}`">
        <div class="row">
          <span class="entry-badge">{{ entry.badge }}</span>
          <span class="mono small muted">{{ entry.transport }}</span>
        </div>
        <h3>{{ entry.title }}</h3>
        <div class="entry-auth small">
          <span class="muted">鉴权方式：</span>{{ entry.auth }}
        </div>
        <ol class="entry-steps">
          <li v-for="(s, idx) in entry.steps" :key="idx">{{ s }}</li>
        </ol>
        <div class="entry-guard small">
          <strong>安全边界：</strong>{{ entry.guardrail }}
        </div>
        <div class="entry-foot">
          <router-link :to="{ name: entry.routeTo.name, query: entry.routeTo.query }" class="btn small">
            {{ entry.routeTo.label }} →
          </router-link>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.diagram-card { padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
.diagram-bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.svg-scroll { width: 100%; overflow-x: auto; padding: 4px 0; }
.wf-svg { width: 100%; min-width: 720px; height: auto; display: block; }

.wf-edge { stroke: var(--border-strong); stroke-width: 1.8; transition: stroke 0.25s; }
.wf-edge.done { stroke: var(--accent); stroke-opacity: 0.65; }
.wf-edge.active { stroke: var(--accent); stroke-width: 2.2; stroke-dasharray: 6 4; animation: wf-dash 1.2s linear infinite; }
@keyframes wf-dash { to { stroke-dashoffset: -20; } }

.retry-arc { stroke: var(--border-strong); stroke-width: 1.5; transition: stroke 0.25s; }
.retry-arc.on { stroke: var(--t-coral); stroke-width: 2; }
.arc-label { font-size: 11px; fill: var(--faint); transition: fill 0.25s; }
.arc-label.on { fill: var(--t-coral); font-weight: 500; }

.wf-node { cursor: pointer; outline: none; }
.node-halo { fill: none; stroke: var(--tone-fg); stroke-width: 1.6; stroke-opacity: 0.45; }
.node-box { fill: var(--surface); stroke: var(--border-strong); stroke-width: 1.4; transition: fill 0.2s, stroke 0.2s; }
.wf-node:hover .node-box { fill: var(--tone-soft); stroke: var(--tone-bd); }
.wf-node.active .node-box { fill: var(--tone-soft); stroke: var(--tone-fg); stroke-width: 2; }
/* 键盘焦点：放在选中态之后，保证选中的节点获得焦点时也能看出来 */
.wf-node:focus-visible .node-box { stroke: var(--accent); stroke-width: 2.5; stroke-dasharray: 5 3; }
.node-pill { fill: var(--tone-soft); stroke: var(--tone-bd); stroke-width: 1; }
.wf-node.active .node-pill { fill: var(--tone-fg); stroke: var(--tone-fg); }
.node-num { font-family: var(--font-mono); font-size: 10.5px; font-weight: 600; fill: var(--tone-fg); }
.wf-node.active .node-num { fill: var(--ink-contrast); }
.node-icon { stroke: var(--tone-fg); }
.node-title { font-family: var(--font-serif); font-size: 15px; font-weight: 600; fill: var(--text); }
.node-sub { font-size: 11px; fill: var(--muted); }

/* 选中详情面板 */
.step-detail {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-left: 3px solid var(--tone-fg);
  border-radius: var(--radius-s);
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.step-tag {
  font-size: 11.5px; font-weight: 600; padding: 1px 8px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.detail-title { font-family: var(--font-serif); font-size: 18px; font-weight: 500; margin-top: 6px; }

.io-strip {
  display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 10px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-s); padding: 10px 14px;
}
.io-box { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.io-label { font-size: 11.5px; color: var(--tone-fg); font-weight: 600; letter-spacing: 0.04em; }
.io-val { font-size: 13px; color: var(--text); }
.io-arrow { color: var(--faint); font-size: 16px; }

.detail-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; font-size: 13.5px; color: var(--text); }
.detail-foot { padding-top: 4px; border-top: 1px dashed var(--border); }

/* 双入口对比卡片 */
.entry-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; }
.entry-card {
  padding: 20px 22px; display: flex; flex-direction: column; gap: 10px;
  border-top: 3px solid var(--tone-fg);
}
.entry-badge {
  font-size: 12px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.entry-card h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }
.entry-auth { padding: 6px 10px; background: var(--surface-2); border-radius: var(--radius-s); }
.entry-steps { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; font-size: 13.5px; }
.entry-guard {
  margin-top: auto; padding: 8px 10px; border-radius: var(--radius-s);
  background: var(--tone-soft); color: var(--tone-fg);
}
.entry-foot { padding-top: 4px; }

/* 色调绑定 */
.tone-pine { --tone-fg: var(--t-pine); --tone-soft: var(--t-pine-soft); --tone-bd: var(--t-pine-bd); }
.tone-amber { --tone-fg: var(--t-amber); --tone-soft: var(--t-amber-soft); --tone-bd: var(--t-amber-bd); }
.tone-indigo { --tone-fg: var(--t-indigo); --tone-soft: var(--t-indigo-soft); --tone-bd: var(--t-indigo-bd); }
.tone-coral { --tone-fg: var(--t-coral); --tone-soft: var(--t-coral-soft); --tone-bd: var(--t-coral-bd); }
.tone-plum { --tone-fg: var(--t-plum); --tone-soft: var(--t-plum-soft); --tone-bd: var(--t-plum-bd); }

@media (max-width: 760px) {
  .diagram-card { padding: 16px; }
  .io-strip { grid-template-columns: 1fr; }
  .io-arrow { transform: rotate(90deg); justify-self: center; }
}
</style>
