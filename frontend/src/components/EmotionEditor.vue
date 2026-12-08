<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { DEFAULT_EMO_WEIGHT, EMO_MODE_LABELS, EMOTIONS, emotionSummary, STYLE_LABELS, type EmoMode, type Segment, type SegmentPatch } from '../api/client'

/**
 * 一段的情绪设置：按风格挑参考录音（默认，适合讲课）/ 情绪向量 / 文字描述，以及强度。
 * 每次改动直接保存（emit patch），由片段卡片统一提示「重新生成后生效」。
 */
const props = defineProps<{ segment: Segment; locked: boolean }>()
const emit = defineEmits<{ patch: [SegmentPatch] }>()

const MODES: EmoMode[] = ['style', 'vector', 'text']
const mode = computed<EmoMode>(() => (props.segment.emo_mode ?? 'style') as EmoMode)
const weight = computed(() => props.segment.emo_weight ?? DEFAULT_EMO_WEIGHT[mode.value])
const customWeight = computed(() => props.segment.emo_weight != null)

const vector = ref<number[]>([])
const text = ref('')
watch(
  () => [props.segment.emo_vector, props.segment.emo_text] as const,
  ([v, t]) => {
    vector.value = v?.length === 8 ? [...v] : Array(8).fill(0)
    text.value = t ?? ''
  },
  { immediate: true },
)

/** 文字描述生成后，模型实际理解出的情绪（音频过时就不显示，免得误导） */
const understood = computed(() =>
  mode.value === 'text' && !props.segment.audio_stale ? emotionSummary(props.segment.current_audio?.emo_vector) : '',
)

function setMode(m: EmoMode) {
  if (m === mode.value) return
  if (m === 'vector') {
    // 切到向量时要有至少一项：沿用上次的向量，没有就从「平静」开始
    const v = vector.value.some((x) => x > 0) ? vector.value : EMOTIONS.map((e) => (e.key === 'calm' ? 0.6 : 0))
    emit('patch', { emo_mode: 'vector', emo_vector: v })
  } else {
    emit('patch', { emo_mode: m })
  }
}

function preset(key: string) {
  emit('patch', { emo_mode: 'vector', emo_vector: EMOTIONS.map((e) => (e.key === key ? 0.8 : 0)) })
}

function saveVector() {
  if (!vector.value.some((x) => x > 0)) {
    // 全部拖到 0 不是有效向量：退回上次保存的值
    vector.value = [...(props.segment.emo_vector ?? Array(8).fill(0))]
    return
  }
  emit('patch', { emo_vector: vector.value.map((x) => Math.round(x * 100) / 100) })
}

function saveText() {
  const t = text.value.trim()
  if (t !== (props.segment.emo_text ?? '')) emit('patch', { emo_text: t })
}

function setWeight(e: Event) {
  const v = Math.round(Number((e.target as HTMLInputElement).value) * 100) / 100
  if (v !== props.segment.emo_weight) emit('patch', { emo_weight: v })
}
</script>

<template>
  <div class="emo">
    <div class="row emo-head">
      <span class="muted">情绪</span>
      <div class="modes" role="radiogroup" aria-label="情绪控制方式">
        <button
          v-for="m in MODES"
          :key="m"
          type="button"
          role="radio"
          class="btn small preset"
          :class="{ on: mode === m }"
          :aria-checked="mode === m"
          :disabled="locked"
          @click="setMode(m)"
        >{{ EMO_MODE_LABELS[m] }}</button>
      </div>
      <span v-if="mode === 'style'" class="faint">用音色里「{{ STYLE_LABELS[segment.style] ?? segment.style }}」风格的参考录音带语气，没有就只用音色参考</span>
    </div>

    <template v-if="mode === 'vector'">
      <div class="row presets">
        <span class="faint">快速设为</span>
        <button v-for="e in EMOTIONS" :key="e.key" type="button" class="btn small link" :disabled="locked" @click="preset(e.key)">{{ e.label }}</button>
      </div>
      <div class="sliders">
        <label v-for="(e, i) in EMOTIONS" :key="e.key" class="slider" :class="{ active: vector[i] > 0 }">
          <span class="name">{{ e.label }}</span>
          <input v-model.number="vector[i]" type="range" min="0" max="1" step="0.05" :disabled="locked" :aria-label="`${e.label}（0–1）`" @change="saveVector" />
          <span class="val">{{ vector[i].toFixed(2) }}</span>
        </label>
      </div>
    </template>

    <div v-else-if="mode === 'text'" class="row">
      <input
        v-model="text"
        class="emo-text"
        maxlength="200"
        :disabled="locked"
        placeholder="如：压着火气、咬牙说（留空就按台词本身判断）"
        aria-label="情绪描述"
        @blur="saveText"
        @keyup.enter="saveText"
      />
      <span v-if="understood" class="faint">模型理解为：{{ understood }}</span>
    </div>

    <div class="row weight">
      <span class="muted">强度</span>
      <input type="range" min="0" max="1" step="0.05" :value="weight" :disabled="locked" aria-label="情绪强度（0–1）" @change="setWeight" />
      <span class="val">{{ weight.toFixed(2) }}</span>
      <span v-if="!customWeight" class="faint">默认</span>
      <button v-else type="button" class="btn small link" :disabled="locked" @click="emit('patch', { emo_weight: null })">恢复默认 {{ DEFAULT_EMO_WEIGHT[mode] }}</button>
      <span v-if="weight > 0.85 && mode !== 'style'" class="faint">太强容易失真、音色变样</span>
    </div>
  </div>
</template>

<style scoped>
.emo { display: flex; flex-direction: column; gap: 8px; padding: 8px 10px; background: var(--surface-2); border-radius: var(--radius-s); font-size: 13px; }
.emo-head, .presets, .weight { gap: 6px; flex-wrap: wrap; }
.modes { display: inline-flex; gap: 4px; }
.preset { min-width: 44px; }
.preset.on { background: var(--ink); color: var(--ink-contrast); border-color: var(--ink); }
.presets .btn.link { padding: 0 4px; }
.sliders { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 4px 16px; }
.slider { display: grid; grid-template-columns: 2.6em 1fr 2.6em; align-items: center; gap: 6px; color: var(--muted); }
.slider.active { color: var(--text); }
.slider input, .weight input[type='range'] { width: 100%; accent-color: var(--accent); }
.weight input[type='range'] { width: 160px; }
.val { font-variant-numeric: tabular-nums; color: var(--muted); }
.emo-text { flex: 1 1 260px; min-width: 0; padding: 2px 8px; }
@media (max-width: 760px) {
  .sliders { grid-template-columns: 1fr; }
}
</style>
