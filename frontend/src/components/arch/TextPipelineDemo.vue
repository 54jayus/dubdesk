<script setup lang="ts">
import { computed, ref } from 'vue'
import { TEXT_DEMO_SCENARIOS } from '../../data/architectureData'

const subject = ref<'electrical' | 'math'>('electrical')
const mode = ref<'conservative' | 'natural'>('conservative')
const showJson = ref(false)

const scenario = computed(() => TEXT_DEMO_SCENARIOS[subject.value])
const stages = computed(() => scenario.value.stages[mode.value])
const jsonText = computed(() => scenario.value.jsonPreview[mode.value])

const SUBJECTS = [
  { id: 'electrical', label: '电学' },
  { id: 'math', label: '数学' },
] as const
const MODES = [
  { id: 'conservative', label: '保守' },
  { id: 'natural', label: '自然口语' },
] as const
</script>

<template>
  <div class="card demo">
    <div class="controls">
      <div class="seg-ctl" role="group" aria-label="内容领域">
        <button v-for="s in SUBJECTS" :key="s.id" type="button" :class="{ on: subject === s.id }" :aria-pressed="subject === s.id" @click="subject = s.id">
          {{ s.label }}
        </button>
      </div>
      <div class="seg-ctl" role="group" aria-label="处理模式">
        <button v-for="m in MODES" :key="m.id" type="button" :class="{ on: mode === m.id }" :aria-pressed="mode === m.id" @click="mode = m.id">
          {{ m.label }}
        </button>
      </div>
    </div>

    <div class="raw">
      <div class="raw-text">{{ scenario.raw }}</div>
      <p class="small muted">{{ scenario.subjectDiffHint }}</p>
    </div>

    <ol class="stages">
      <li v-for="st in stages" :key="st.id">
        <span class="num mono">{{ st.step }}</span>
        <div class="body">
          <div class="name">{{ st.name }}</div>
          <div class="out">
            <template v-if="st.tokens?.length">
              <span v-for="(tk, ti) in st.tokens" :key="ti" :class="['tok', `tok-${tk.kind}`]">{{ tk.text }}</span>
            </template>
            <template v-else>{{ st.after }}</template>
          </div>
          <p class="small muted">{{ st.note }}</p>
        </div>
      </li>
    </ol>

    <div class="foot small muted">
      <span class="legend"><span class="tok tok-dict">词典</span><span class="tok tok-rule">规则</span><span class="tok tok-pinyin">多音字</span><span class="tok tok-meta">语气停顿</span></span>
      <button type="button" class="btn small ghost" :aria-expanded="showJson" @click="showJson = !showJson">
        {{ showJson ? '收起片段数据' : '看片段数据' }}
      </button>
    </div>

    <div v-if="showJson" class="json">
      <p class="small muted">最终交给编辑页和生成队列的片段（<code>SegmentDraft</code>）</p>
      <pre class="mono">{{ jsonText }}</pre>
    </div>
  </div>
</template>

<style scoped>
.demo { padding: 20px 24px; display: flex; flex-direction: column; gap: 18px; }

.controls { display: flex; gap: 12px; flex-wrap: wrap; }
.seg-ctl { display: inline-flex; gap: 2px; padding: 3px; background: var(--surface-2); border-radius: 999px; }
.seg-ctl button {
  border: none; background: none; padding: 4px 14px; border-radius: 999px; cursor: pointer;
  color: var(--muted); font-size: 13px; transition: background 0.2s, color 0.2s;
}
.seg-ctl button.on { background: var(--surface); color: var(--text); box-shadow: var(--shadow), 0 0 0 1px var(--border); }

.raw { display: flex; flex-direction: column; gap: 4px; }
.raw-text { font-family: var(--font-serif); font-size: 17px; line-height: 1.6; }
.raw p { margin: 0; }

.stages { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--border); }
.stages li { display: grid; grid-template-columns: 28px 1fr; gap: 8px; padding: 14px 0; border-bottom: 1px solid var(--border); }
.num { font-size: 12px; color: var(--faint); padding-top: 1px; }
.body { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.name { font-weight: 600; font-size: 13.5px; }
.out { font-size: 14px; line-height: 1.9; word-break: break-word; }
.body p { margin: 0; }

/* 标记沿用编辑页的高亮色 */
.tok { border-radius: 3px; }
.tok-strip { font-family: var(--font-mono); font-size: 12px; color: var(--faint); margin-right: 6px; }
.tok-dict { background: var(--hl-info); padding: 1px 3px; }
.tok-rule { background: linear-gradient(transparent 60%, var(--hl-warn) 60%, var(--hl-warn) 92%, transparent 92%); padding: 0 2px; }
.tok-pinyin { color: var(--accent); text-decoration: underline dotted; text-underline-offset: 4px; }
.tok-meta {
  font-family: var(--font-mono); font-size: 12px; color: var(--muted);
  background: var(--surface-2); padding: 1px 6px; margin-right: 6px;
}

.foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.legend { display: inline-flex; gap: 12px; flex-wrap: wrap; align-items: center; }
.legend .tok { font-size: 12px; color: var(--text); }
.legend .tok-meta { margin: 0; }

.json p { margin: 0 0 6px; }
.json pre { margin: 0; padding: 12px 14px; background: var(--surface-2); border-radius: var(--radius-s); font-size: 12.5px; line-height: 1.6; overflow-x: auto; }

@media (max-width: 760px) {
  .demo { padding: 16px; }
}
</style>
