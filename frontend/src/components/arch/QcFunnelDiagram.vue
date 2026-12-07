<script setup lang="ts">
import { computed } from 'vue'
import { QC_LAYERS, retryLabel, type RetrySettings } from '../../data/architectureData'

const props = defineProps<{ retry: RetrySettings | null }>()

const retryOn = computed(() => props.retry?.qc_auto_retry ?? true)
const retryText = computed(() => retryLabel(props.retry))
// 胶囊宽度随文字长度变化（中文约 11px/字），中心保持在 x=322
const retryPillW = computed(() => Math.max(244, Math.round(retryText.value.length * 10.6 + 28)))

// 示意数据：用来说明分流思路，不是统计结果
const EXAMPLE = { total: 40, pass: 36, retried: 3, review: 1 }
const pct = (n: number) => `${(n / EXAMPLE.total) * 100}%`
</script>

<template>
  <div class="qc-wrap stack">
    <!-- 三层防线与自动重试闭环 SVG 图 -->
    <div class="card qc-diagram">
      <div class="svg-scroll">
        <svg
          class="qc-svg"
          viewBox="0 0 960 198"
          role="img"
          aria-label="三层自动质检闭环：声学指标快筛、FunASR 拼音对齐与自动换种子重试、多音字与密集字母风险提示"
        >
          <defs>
            <marker id="qc-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--border-strong)" />
            </marker>
            <marker id="qc-retry" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M1,1.5 L8.5,5 L1,8.5 Z" fill="var(--t-coral)" />
            </marker>
          </defs>

          <!-- 输入节点：合成音频 -->
          <g transform="translate(18, 42)">
            <rect width="122" height="72" rx="10" class="qc-io-box" />
            <text x="61" y="31" text-anchor="middle" class="qc-io-title">单段合成音频</text>
            <text x="61" y="51" text-anchor="middle" class="qc-io-sub">-16 LUFS 后处理</text>
          </g>

          <line x1="140" y1="78" x2="176" y2="78" class="qc-line" marker-end="url(#qc-arrow)" />

          <!-- L1 -->
          <g transform="translate(178, 34)" class="tone-amber">
            <rect width="176" height="88" rx="11" class="qc-box" />
            <rect x="12" y="11" width="28" height="18" rx="9" class="qc-pill" />
            <text x="26" y="23.5" text-anchor="middle" class="qc-pill-t">L1</text>
            <text x="48" y="24" class="qc-title">声学指标快筛</text>
            <text x="14" y="48" class="qc-sub">语速 · 静音占比 · 削波</text>
            <text x="14" y="68" class="qc-meta">拦截崩坏/截断 · 成本≈0</text>
          </g>

          <line x1="354" y1="78" x2="390" y2="78" class="qc-line" marker-end="url(#qc-arrow)" />

          <!-- L2 -->
          <g transform="translate(392, 34)" class="tone-coral">
            <rect width="194" height="88" rx="11" class="qc-box" />
            <rect x="12" y="11" width="28" height="18" rx="9" class="qc-pill" />
            <text x="26" y="23.5" text-anchor="middle" class="qc-pill-t">L2</text>
            <text x="48" y="24" class="qc-title">FunASR 拼音回检</text>
            <text x="14" y="48" class="qc-sub">无声调拼音 difflib 对齐</text>
            <text x="14" y="68" class="qc-meta">拦截漏字/重复/错字母</text>
          </g>

          <line x1="586" y1="78" x2="622" y2="78" class="qc-line" marker-end="url(#qc-arrow)" />

          <!-- L3 -->
          <g transform="translate(624, 34)" class="tone-indigo">
            <rect width="180" height="88" rx="11" class="qc-box" />
            <rect x="12" y="11" width="28" height="18" rx="9" class="qc-pill" />
            <text x="26" y="23.5" text-anchor="middle" class="qc-pill-t">L3</text>
            <text x="48" y="24" class="qc-title">风险词标红提示</text>
            <text x="14" y="48" class="qc-sub">g2pM 多音字 + 密集字母</text>
            <text x="14" y="68" class="qc-meta">弥补 ASR 声调盲区</text>
          </g>

          <line x1="804" y1="78" x2="834" y2="78" class="qc-line" marker-end="url(#qc-arrow)" />

          <!-- 输出节点 -->
          <g transform="translate(836, 42)" class="tone-pine">
            <rect width="108" height="72" rx="10" class="qc-out-box" />
            <text x="54" y="31" text-anchor="middle" class="qc-out-title">定向试听</text>
            <text x="54" y="51" text-anchor="middle" class="qc-io-sub">只听可疑段</text>
          </g>

          <!-- 自动重试闭环（L1/L2 未通过 -> 换 Seed 重试） -->
          <g :class="{ 'retry-off': !retryOn }">
            <path
              d="M 489 122 L 489 164 L 79 164 L 79 116"
              fill="none"
              class="retry-path"
              :marker-end="retryOn ? 'url(#qc-retry)' : undefined"
            />
            <path d="M 266 122 L 266 164" fill="none" class="retry-path" />
            <rect :x="322 - retryPillW / 2" y="150" :width="retryPillW" height="26" rx="13" class="retry-pill" />
            <text x="322" y="167" text-anchor="middle" class="retry-text">{{ retryText }}</text>
          </g>
        </svg>
      </div>

      <!-- 分流示意条（示意数据，非统计结果） -->
      <div class="yield-box">
        <div class="row">
          <strong class="small">分流示意：一篇 {{ EXAMPLE.total }} 段的讲稿</strong>
          <span class="example-tag small">示意数据 · 非实测</span>
          <span class="spacer" />
          <span class="small muted">质检的目标是把人工试听集中到少数可疑片段，实际比例取决于文稿与引擎</span>
        </div>
        <div
          class="yield-bar"
          role="img"
          :aria-label="`示意：${EXAMPLE.total} 段中 ${EXAMPLE.pass} 段首次通过，${EXAMPLE.retried} 段重试后通过，${EXAMPLE.review} 段待人工确认`"
        >
          <div class="yb pass" :style="{ width: pct(EXAMPLE.pass) }">{{ EXAMPLE.pass }} 段 · 自动通过</div>
          <div class="yb retried" :style="{ width: pct(EXAMPLE.retried) }" :title="`${EXAMPLE.retried} 段重试通过`">{{ EXAMPLE.retried }}</div>
          <div class="yb review" :style="{ width: pct(EXAMPLE.review) }" :title="`${EXAMPLE.review} 段待确认`">{{ EXAMPLE.review }}</div>
        </div>
        <div class="row small muted yield-legend">
          <span><i class="yd pass" />首次通过：{{ EXAMPLE.pass }} 段</span>
          <span><i class="yd retried" />换种子重试后通过：{{ EXAMPLE.retried }} 段（自动择优）</span>
          <span><i class="yd review" />待确认：{{ EXAMPLE.review }} 段（进入「只看需要试听的」）</span>
        </div>
      </div>
    </div>

    <!-- 三层详细拆解卡片 -->
    <div class="qc-grid">
      <article v-for="layer in QC_LAYERS" :key="layer.level" class="card qc-card" :class="`tone-${layer.tone}`">
        <div class="row">
          <span class="qc-lvl mono">{{ layer.level }}</span>
          <span class="small muted">{{ layer.cost }}</span>
        </div>
        <h3>{{ layer.title }}</h3>
        <p class="small muted qc-subline">{{ layer.subtitle }}</p>
        <ul class="qc-list">
          <li v-for="(c, i) in layer.checks" :key="i">{{ c }}</li>
        </ul>
        <div class="qc-meta-box small">
          <div><span class="muted">捕获问题：</span>{{ layer.catches }}</div>
          <div><span class="muted">处理动作：</span>{{ layer.action }}</div>
        </div>
        <div class="small muted qc-code"><code>{{ layer.codePath }}</code></div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.qc-diagram { padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
.svg-scroll { width: 100%; overflow-x: auto; }
.qc-svg { width: 100%; min-width: 740px; height: auto; display: block; }

.qc-io-box { fill: var(--surface-2); stroke: var(--border-strong); stroke-width: 1.3; }
.qc-io-title { font-size: 13px; font-weight: 600; fill: var(--text); }
.qc-io-sub { font-size: 11px; fill: var(--muted); }

.qc-out-box { fill: var(--t-pine-soft); stroke: var(--t-pine); stroke-width: 1.6; }
.qc-out-title { font-size: 13.5px; font-weight: 600; fill: var(--t-pine); }

.qc-line { stroke: var(--border-strong); stroke-width: 1.6; }
.qc-box { fill: var(--tone-soft); stroke: var(--tone-bd); stroke-width: 1.5; }
.qc-pill { fill: var(--tone-fg); }
.qc-pill-t { font-family: var(--font-mono); font-size: 10.5px; font-weight: 600; fill: var(--ink-contrast); }
.qc-title { font-size: 13.5px; font-weight: 600; fill: var(--text); }
.qc-sub { font-size: 11.2px; fill: var(--text); opacity: 0.85; }
.qc-meta { font-size: 10.8px; fill: var(--tone-fg); font-weight: 500; }

.retry-path { stroke: var(--t-coral); stroke-width: 1.7; stroke-dasharray: 5 4; }
.retry-pill { fill: var(--t-coral-soft); stroke: var(--t-coral-bd); stroke-width: 1.2; }
.retry-text { font-size: 11px; font-weight: 600; fill: var(--t-coral); }
.retry-off .retry-path { stroke: var(--faint); }
.retry-off .retry-pill { fill: var(--surface-2); stroke: var(--border); }
.retry-off .retry-text { fill: var(--muted); }
.example-tag {
  padding: 0 8px; border-radius: 999px; line-height: 20px;
  background: var(--surface); border: 1px dashed var(--border-strong); color: var(--muted);
}

.yield-box {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-s);
  padding: 14px 16px; display: flex; flex-direction: column; gap: 10px;
}
.yield-bar {
  display: flex; height: 28px; border-radius: 6px; overflow: hidden; gap: 2px;
  font-size: 12px; font-weight: 600;
}
.yb { display: flex; align-items: center; justify-content: center; white-space: nowrap; overflow: hidden; }
.yb.pass { background: var(--ok-soft); color: var(--ok); border: 1px solid color-mix(in srgb, var(--ok) 35%, transparent); }
.yb.retried { background: var(--t-amber-soft); color: var(--t-amber); border: 1px solid var(--t-amber-bd); }
.yb.review { background: var(--t-coral-soft); color: var(--t-coral); border: 1px solid var(--t-coral-bd); }

.yield-legend { gap: 16px; }
.yd { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; vertical-align: middle; }
.yd.pass { background: var(--ok); }
.yd.retried { background: var(--t-amber); }
.yd.review { background: var(--t-coral); }

.qc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
.qc-card {
  padding: 20px 22px; display: flex; flex-direction: column; gap: 10px;
  border-top: 3px solid var(--tone-fg);
}
.qc-lvl {
  font-size: 12px; font-weight: 600; padding: 1px 9px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.qc-card h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }
.qc-subline { margin: -4px 0 0; }
.qc-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; font-size: 13.2px; }
.qc-meta-box {
  margin-top: auto; background: var(--surface-2); border-radius: var(--radius-s);
  padding: 10px 12px; display: flex; flex-direction: column; gap: 4px;
}
.qc-code { padding-top: 4px; }

@media (max-width: 760px) {
  .qc-diagram, .qc-card { padding: 16px; }
}
</style>
