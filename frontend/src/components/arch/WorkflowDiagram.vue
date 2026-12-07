<script setup lang="ts">
import { computed, ref } from 'vue'
import { ENTRY_MODES, WORKFLOW_STEPS, retryLabel, type RetrySettings, type WorkflowStep } from '../../data/architectureData'

const props = defineProps<{ retry: RetrySettings | null }>()
const retryOn = computed(() => props.retry?.qc_auto_retry ?? true)
const retryText = computed(() => retryLabel(props.retry, true))

const activeId = ref<string>(WORKFLOW_STEPS[0]!.id)
const activeStep = computed<WorkflowStep>(
  () => WORKFLOW_STEPS.find((s) => s.id === activeId.value) ?? WORKFLOW_STEPS[0]!,
)
const activeIndex = computed(() => WORKFLOW_STEPS.findIndex((s) => s.id === activeStep.value.id))
const retryHot = computed(() => retryOn.value && (activeId.value === 'qc' || activeId.value === 'synthesize'))

function step(delta: number) {
  const n = WORKFLOW_STEPS.length
  activeId.value = WORKFLOW_STEPS[(activeIndex.value + delta + n) % n]!.id
}

</script>

<template>
  <div class="wf stack">
    <div class="card wf-card">
      <div class="flow">
        <ol class="steps" aria-label="配音工作流">
          <li v-for="s in WORKFLOW_STEPS" :key="s.id">
            <button
              type="button"
              class="step"
              :class="{ on: s.id === activeId }"
              :aria-pressed="s.id === activeId"
              :aria-label="`第 ${s.num} 步：${s.short}`"
              @click="activeId = s.id"
            >
              <span class="step-num mono">{{ s.num }}</span>
              <span class="step-title">{{ s.short }}</span>
              <span class="step-tag">{{ s.tag }}</span>
            </button>
          </li>
        </ol>
        <!-- 质检没通过时回到合成：括住第 4、5 步 -->
        <div class="retry" :class="{ hot: retryHot, off: !retryOn }">
          <span class="retry-bracket" aria-hidden="true" />
          <span class="retry-label">↺ {{ retryText }}</span>
        </div>
      </div>

      <div class="detail">
        <div class="detail-head">
          <h3>{{ activeStep.num }}. {{ activeStep.title }}</h3>
          <div class="row">
            <button type="button" class="btn small ghost" aria-label="上一步" @click="step(-1)">‹</button>
            <span class="small muted mono">{{ activeIndex + 1 }} / {{ WORKFLOW_STEPS.length }}</span>
            <button type="button" class="btn small ghost" aria-label="下一步" @click="step(1)">›</button>
          </div>
        </div>

        <dl class="io">
          <div><dt>输入</dt><dd>{{ activeStep.input }}</dd></div>
          <div><dt>输出</dt><dd>{{ activeStep.output }}</dd></div>
        </dl>

        <ul class="points">
          <li v-for="(h, i) in activeStep.highlights" :key="i">{{ h }}</li>
        </ul>

        <div class="detail-foot small muted">
          <code>{{ activeStep.codePath }}</code>
          <router-link
            v-if="activeStep.routeTo"
            :to="{ name: activeStep.routeTo.name, query: activeStep.routeTo.query }"
          >
            {{ activeStep.routeTo.label }} →
          </router-link>
        </div>
      </div>
    </div>

    <div class="entry-grid">
      <div v-for="e in ENTRY_MODES" :key="e.id" class="card entry">
        <div class="entry-head">
          <h3>{{ e.title }}</h3>
          <span class="mono small muted">{{ e.transport }}</span>
        </div>
        <p class="small muted">登录方式：{{ e.auth }}</p>
        <ol class="points">
          <li v-for="(s, i) in e.steps" :key="i">{{ s }}</li>
        </ol>
        <p class="small muted entry-guard">{{ e.guardrail }}</p>
        <router-link :to="{ name: e.routeTo.name, query: e.routeTo.query }" class="small entry-link">
          {{ e.routeTo.label }} →
        </router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wf-card { padding: 20px 24px; display: flex; flex-direction: column; gap: 18px; }
.flow { display: flex; flex-direction: column; gap: 8px; }
.steps { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px; }
.steps li { position: relative; display: flex; }
/* 步骤之间的箭头 */
.steps li + li::before {
  content: '→'; position: absolute; left: -11px; top: 50%; transform: translateY(-50%);
  width: 10px; text-align: center; font-size: 12px; color: var(--faint);
}
.step {
  flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 1px;
  padding: 10px 12px; text-align: left; cursor: pointer;
  background: var(--surface); border: 1px solid var(--border-strong); border-radius: 8px;
  transition: border-color 0.15s, background 0.15s;
}
.step:hover { background: var(--surface-2); }
.step.on { border-color: var(--ink); box-shadow: inset 0 0 0 0.5px var(--ink); }
.step:focus-visible { outline: none; box-shadow: var(--focus); }
.step-num { font-size: 11px; color: var(--faint); }
.step.on .step-num { color: var(--text); }
.step-title { font-family: var(--font-serif); font-size: 16px; color: var(--text); }
.step-tag { font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }

/* 第 4、5 步下方的重试括号：网格 6 列，括号占第 4–5 列 */
.retry { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); column-gap: 12px; row-gap: 2px; }
.retry-bracket {
  grid-column: 4 / 6; height: 8px; margin: 0 30%;
  border: 1px dashed var(--border-strong); border-top: none; border-radius: 0 0 6px 6px;
  transition: border-color 0.2s;
}
.retry-label { grid-column: 3 / 7; text-align: center; font-size: 11.5px; color: var(--faint); transition: color 0.2s; }
.retry.hot .retry-bracket { border-color: var(--warn); }
.retry.hot .retry-label { color: var(--warn); }
.retry.off { opacity: 0.6; }

.detail { border-top: 1px solid var(--border); padding-top: 18px; display: flex; flex-direction: column; gap: 14px; }
.detail-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.detail-head h3 { font-family: var(--font-serif); font-size: 18px; font-weight: 500; }

.io { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin: 0; }
.io dt { font-size: 12px; color: var(--faint); }
.io dd { margin: 2px 0 0; }

.points { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 6px; }
.points li::marker { color: var(--faint); }

.detail-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

.entry-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }
.entry { padding: 20px 22px; display: flex; flex-direction: column; gap: 10px; }
.entry-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.entry h3 { font-family: var(--font-serif); font-size: 17px; font-weight: 500; }
.entry p { margin: 0; }
.entry-guard { margin-top: auto !important; padding-top: 10px; border-top: 1px solid var(--border); }
.entry-link { align-self: flex-start; }

@media (max-width: 900px) {
  .steps { grid-template-columns: repeat(3, minmax(0, 1fr)); row-gap: 10px; }
  .steps li:nth-child(4)::before { display: none; }
  .step-tag { white-space: normal; }
  .retry { display: block; }
  .retry-bracket { display: none; }
}

@media (max-width: 760px) {
  .wf-card, .entry { padding: 16px; }
  .io { grid-template-columns: 1fr; }
}
</style>
