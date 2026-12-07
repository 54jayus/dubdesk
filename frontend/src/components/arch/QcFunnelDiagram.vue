<script setup lang="ts">
import { computed } from 'vue'
import { QC_LAYERS, retryLabel, type RetrySettings } from '../../data/architectureData'

const props = defineProps<{ retry: RetrySettings | null }>()

const retryOn = computed(() => props.retry?.qc_auto_retry ?? true)
const retryText = computed(() => retryLabel(props.retry))

// 一行方框：输入、三层检查、人工试听
const BOXES = [
  { id: 'in', kicker: '输入', title: '一段合成音频', sub: '-16 LUFS' },
  { id: 'l1', kicker: '第一层', title: '声学检查', sub: '语速、静音、削波' },
  { id: 'l2', kicker: '第二层', title: '转写回检', sub: '转写后按拼音比对' },
  { id: 'l3', kicker: '第三层', title: '多音字提示', sub: '声调、密集字母' },
  { id: 'out', kicker: '输出', title: '人工试听', sub: '只听挑出来的' },
] as const

// 示意数据：用来说明分流的思路，不是统计结果
const EXAMPLE = { total: 40, pass: 36, retried: 3, review: 1 }
const pct = (n: number) => `${(n / EXAMPLE.total) * 100}%`
</script>

<template>
  <div class="qc stack">
    <div class="card qc-card">
      <div class="flow">
        <ol class="boxes" aria-label="三层自动质检">
          <li v-for="b in BOXES" :key="b.id" :class="['box', `box-${b.id}`]">
            <span class="kicker">{{ b.kicker }}</span>
            <span class="title">{{ b.title }}</span>
            <span class="sub">{{ b.sub }}</span>
          </li>
        </ol>
        <!-- 第一、二层没通过：回到输入，换种子重新合成。括号括住输入到第二层 -->
        <div class="retry" :class="{ off: !retryOn }">
          <span class="retry-bracket" aria-hidden="true" />
          <span class="retry-label">↺ {{ retryText }}</span>
        </div>
      </div>

      <div class="example">
        <p class="small">
          <span>举个例子：一篇 {{ EXAMPLE.total }} 段的讲稿</span>
          <span class="muted">（示意数据，不是统计结果；实际比例取决于文稿和引擎）</span>
        </p>
        <div
          class="bar"
          role="img"
          :aria-label="`示意：${EXAMPLE.total} 段中 ${EXAMPLE.pass} 段一次通过，${EXAMPLE.retried} 段重试后通过，${EXAMPLE.review} 段需要人听`"
        >
          <span class="seg pass" :style="{ width: pct(EXAMPLE.pass) }" />
          <span class="seg retried" :style="{ width: pct(EXAMPLE.retried) }" />
          <span class="seg review" :style="{ width: pct(EXAMPLE.review) }" />
        </div>
        <div class="legend small muted">
          <span><i class="sw pass" />一次通过 {{ EXAMPLE.pass }} 段</span>
          <span><i class="sw retried" />重试后通过 {{ EXAMPLE.retried }} 段</span>
          <span><i class="sw review" />需要人听 {{ EXAMPLE.review }} 段，出现在「只看需要试听的」里</span>
        </div>
      </div>
    </div>

    <div class="layer-grid">
      <div v-for="layer in QC_LAYERS" :key="layer.level" class="card layer">
        <div class="small muted">{{ layer.level }} · {{ layer.cost }}</div>
        <h3>{{ layer.title }}</h3>
        <ul class="points">
          <li v-for="(c, i) in layer.checks" :key="i">{{ c }}</li>
        </ul>
        <dl class="layer-dl small">
          <div><dt>能发现</dt><dd>{{ layer.catches }}</dd></div>
          <div><dt>发现后</dt><dd>{{ layer.action }}</dd></div>
        </dl>
        <code class="small layer-code">{{ layer.codePath }}</code>
      </div>
    </div>
  </div>
</template>

<style scoped>
.qc-card { padding: 20px 24px; display: flex; flex-direction: column; gap: 18px; }
.flow { display: flex; flex-direction: column; gap: 8px; }
.boxes { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; }
.box {
  position: relative; display: flex; flex-direction: column; gap: 1px; min-width: 0;
  padding: 10px 12px; border: 1px solid var(--border-strong); border-radius: 8px; background: var(--surface);
}
.box + .box::before {
  content: '→'; position: absolute; left: -12px; top: 50%; transform: translateY(-50%);
  width: 12px; text-align: center; font-size: 12px; color: var(--faint);
}
.box-in { background: var(--surface-2); border-color: var(--border); }
.box-out { border-color: var(--ink); box-shadow: inset 0 0 0 0.5px var(--ink); }
.kicker { font-size: 11.5px; color: var(--faint); }
.title { font-family: var(--font-serif); font-size: 16px; color: var(--text); }
.sub { font-size: 12px; color: var(--muted); }

/* 重试回路是图里唯一用颜色的地方 */
.retry { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); column-gap: 12px; row-gap: 2px; }
.retry-bracket {
  grid-column: 1 / 4; height: 8px; margin: 0 16% 0 16%;
  border: 1px dashed var(--warn); border-top: none; border-radius: 0 0 6px 6px;
}
.retry-label { grid-column: 1 / 4; text-align: center; font-size: 12px; color: var(--warn); }
.retry.off .retry-bracket { border-color: var(--border-strong); }
.retry.off .retry-label { color: var(--faint); }

.example { border-top: 1px solid var(--border); padding-top: 16px; display: flex; flex-direction: column; gap: 10px; }
.example p { margin: 0; }
.bar { display: flex; gap: 2px; height: 8px; border-radius: 4px; overflow: hidden; }
.seg { display: block; height: 100%; }
.seg.pass, .sw.pass { background: var(--ok); opacity: 0.55; }
.seg.retried, .sw.retried { background: var(--warn); opacity: 0.7; }
.seg.review, .sw.review { background: var(--danger); }
.legend { display: flex; gap: 18px; flex-wrap: wrap; }
.sw { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 6px; vertical-align: 0; }

.layer-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
.layer { padding: 20px 22px; display: flex; flex-direction: column; gap: 10px; }
.layer h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; margin-top: -4px; }
.points { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 5px; font-size: 13.5px; }
.points li::marker { color: var(--faint); }
.layer-dl { margin: 0; padding-top: 10px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 6px; }
.layer-dl dt { color: var(--faint); }
.layer-dl dd { margin: 0; }
.layer-code { align-self: flex-start; margin-top: auto; }

@media (max-width: 900px) {
  .boxes { grid-template-columns: 1fr 1fr; }
  .box + .box::before { display: none; }
  .retry { display: block; }
  .retry-bracket { display: none; }
}

@media (max-width: 760px) {
  .qc-card, .layer { padding: 16px; }
}
</style>
