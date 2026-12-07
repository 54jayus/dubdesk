<script setup lang="ts">
import { computed, ref } from 'vue'
import { TEXT_DEMO_SCENARIOS } from '../../data/architectureData'

const subject = ref<'electrical' | 'math'>('electrical')
const mode = ref<'conservative' | 'natural'>('conservative')
const showJson = ref(false)

const scenario = computed(() => TEXT_DEMO_SCENARIOS[subject.value])
const stages = computed(() => scenario.value.stages[mode.value])
const jsonText = computed(() => scenario.value.jsonPreview[mode.value])
</script>

<template>
  <div class="card demo-card stack">
    <!-- 顶部交互切换栏 -->
    <div class="demo-controls">
      <div class="control-group">
        <span class="small muted">内容领域：</span>
        <div class="seg-group" role="group" aria-label="切换内容领域">
          <button type="button" :class="{ on: subject === 'electrical' }" @click="subject = 'electrical'">
            电学（∥ 读「并」）
          </button>
          <button type="button" :class="{ on: subject === 'math' }" @click="subject = 'math'">
            数学（∥ 读「平行于」）
          </button>
        </div>
      </div>

      <div class="control-group">
        <span class="small muted">处理模式：</span>
        <div class="seg-group" role="group" aria-label="切换处理模式">
          <button type="button" :class="{ on: mode === 'conservative' }" @click="mode = 'conservative'">
            保守模式
          </button>
          <button type="button" :class="{ on: mode === 'natural' }" @click="mode = 'natural'">
            自然口语模式
          </button>
        </div>
      </div>

      <div class="spacer" />

      <button type="button" class="btn small ghost" @click="showJson = !showJson">
        {{ showJson ? '隐藏片段协议 JSON' : '查看片段协议 JSON' }}
      </button>
    </div>

    <!-- 原始文稿输入条 -->
    <div class="raw-box">
      <div class="raw-head">
        <span class="raw-badge">原始讲稿输入</span>
        <span class="small muted">{{ scenario.subjectDiffHint }}</span>
      </div>
      <div class="raw-text mono">{{ scenario.raw }}</div>
    </div>

    <!-- 6 级可视化变形轨道 -->
    <div class="pipe-grid">
      <div v-for="(st, idx) in stages" :key="st.id" class="pipe-step" :class="`tone-${st.tone}`">
        <div class="pipe-rail" aria-hidden="true">
          <span class="pipe-dot mono">{{ st.step }}</span>
          <span v-if="idx < stages.length - 1" class="pipe-line" />
        </div>

        <div class="pipe-body">
          <div class="pipe-head">
            <strong>{{ st.name }}</strong>
            <span class="pipe-tag">{{ st.tag }}</span>
          </div>

          <div class="pipe-output">
            <template v-if="st.tokens?.length">
              <span v-for="(tk, ti) in st.tokens" :key="ti" :class="['tok', `tok-${tk.kind}`]">
                {{ tk.text }}
              </span>
            </template>
            <template v-else>{{ st.after }}</template>
          </div>

          <p class="pipe-note small muted">{{ st.note }}</p>
        </div>
      </div>
    </div>

    <!-- 图例说明 + 优先级提示 -->
    <div class="legend-bar small">
      <span class="legend-item"><i class="sw sw-strip" />结构剥离（入时间轴）</span>
      <span class="legend-item"><i class="sw sw-dict" />人工词典替换（最高优先）</span>
      <span class="legend-item"><i class="sw sw-rule" />学科规则 / wetext</span>
      <span class="legend-item"><i class="sw sw-pinyin" />多音字锁定</span>
      <span class="legend-item"><i class="sw sw-meta" />韵律控制元数据</span>
      <span class="spacer" />
      <span class="muted">优先级：<strong>人工词典 &gt; 学科规则 &gt; LLM 判断</strong></span>
    </div>

    <!-- 可展开的结构化片段 JSON 协议 -->
    <Transition name="fade">
      <div v-if="showJson" class="json-box">
        <div class="small muted json-head">
          <span>输出到工作台与合成队列的统一片段结构（<code>SegmentDraft</code>）</span>
          <span class="mono">{{ subject }} · {{ mode }}</span>
        </div>
        <pre class="mono">{{ jsonText }}</pre>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.demo-card { padding: 22px 24px; }
.demo-controls { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.control-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.seg-group {
  display: inline-flex; background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 999px; padding: 2px; gap: 2px;
}
.seg-group button {
  border: none; background: transparent; padding: 4px 12px; border-radius: 999px;
  font-size: 12.5px; color: var(--muted); cursor: pointer; transition: background 0.15s, color 0.15s;
}
.seg-group button:hover { color: var(--text); }
.seg-group button.on { background: var(--ink); color: var(--ink-contrast); }

.raw-box {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-s);
  padding: 12px 16px; display: flex; flex-direction: column; gap: 6px;
}
.raw-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.raw-badge {
  font-size: 11.5px; font-weight: 600; padding: 1px 8px; border-radius: 999px;
  background: var(--ink); color: var(--ink-contrast);
}
.raw-text { font-size: 14px; color: var(--text); word-break: break-all; }

.pipe-grid { display: flex; flex-direction: column; gap: 0; }
.pipe-step { display: grid; grid-template-columns: 36px 1fr; gap: 14px; }
.pipe-rail { display: flex; flex-direction: column; align-items: center; }
.pipe-dot {
  width: 28px; height: 28px; border-radius: 50%; flex: none;
  display: flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 600;
  background: var(--tone-soft); color: var(--tone-fg); border: 1.5px solid var(--tone-bd);
}
.pipe-line { width: 2px; flex: 1; min-height: 18px; background: var(--border); margin: 3px 0; }

.pipe-body { padding: 2px 0 18px; display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.pipe-step:last-child .pipe-body { padding-bottom: 2px; }
.pipe-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pipe-tag {
  font-size: 11.5px; padding: 0 8px; line-height: 20px; border-radius: 999px;
  background: var(--tone-soft); color: var(--tone-fg); border: 1px solid var(--tone-bd);
}
.pipe-output {
  background: var(--surface); border: 1px solid var(--border); border-left: 3px solid var(--tone-fg);
  border-radius: var(--radius-s); padding: 8px 12px; font-size: 13.5px; line-height: 1.75;
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px;
}
.pipe-note { margin: 0; }

.tok { border-radius: 4px; }
.tok-plain { color: var(--text); }
.tok-strip {
  background: var(--t-pine-soft); color: var(--t-pine); border: 1px dashed var(--t-pine-bd);
  padding: 0 6px; font-size: 12px; font-family: var(--font-mono); margin-right: 4px;
}
.tok-dict {
  background: var(--t-amber-soft); color: var(--t-amber); border: 1px solid var(--t-amber-bd);
  padding: 0 6px; font-weight: 600; font-family: var(--font-mono); font-size: 12.5px;
}
.tok-rule {
  background-image: linear-gradient(transparent 58%, var(--hl-warn) 58%, var(--hl-warn) 94%, transparent 94%);
  padding: 0 3px; font-weight: 500;
}
.tok-pinyin {
  background: var(--t-indigo-soft); color: var(--t-indigo); border: 1px solid var(--t-indigo-bd);
  padding: 0 6px; font-weight: 500;
}
.tok-meta {
  background: var(--surface-2); color: var(--muted); border: 1px solid var(--border);
  padding: 0 7px; font-family: var(--font-mono); font-size: 12px;
}

.legend-bar {
  display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
  padding-top: 12px; border-top: 1px solid var(--border);
}
.legend-item { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); }
.sw { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.sw-strip { background: var(--t-pine-soft); border: 1px solid var(--t-pine); }
.sw-dict { background: var(--t-amber-soft); border: 1px solid var(--t-amber); }
.sw-rule { background: var(--hl-warn); }
.sw-pinyin { background: var(--t-indigo-soft); border: 1px solid var(--t-indigo); }
.sw-meta { background: var(--surface-2); border: 1px solid var(--border-strong); }

.json-box {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-s);
  padding: 12px 14px;
}
.json-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.json-box pre { margin: 0; font-size: 12.5px; line-height: 1.6; overflow-x: auto; color: var(--text); }

.tone-pine { --tone-fg: var(--t-pine); --tone-soft: var(--t-pine-soft); --tone-bd: var(--t-pine-bd); }
.tone-amber { --tone-fg: var(--t-amber); --tone-soft: var(--t-amber-soft); --tone-bd: var(--t-amber-bd); }
.tone-indigo { --tone-fg: var(--t-indigo); --tone-soft: var(--t-indigo-soft); --tone-bd: var(--t-indigo-bd); }
.tone-coral { --tone-fg: var(--t-coral); --tone-soft: var(--t-coral-soft); --tone-bd: var(--t-coral-bd); }
.tone-plum { --tone-fg: var(--t-plum); --tone-soft: var(--t-plum-soft); --tone-bd: var(--t-plum-bd); }

@media (max-width: 760px) {
  .demo-card { padding: 16px; }
}
</style>
