<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onAudioPlay, onAudioRelease } from '../audio'

const props = defineProps<{
  src: string
  duration?: number
  compact?: boolean
}>()
const emit = defineEmits<{ ended: []; play: [] }>()

const audioEl = ref<HTMLAudioElement | null>(null)
const activated = ref(false)
const playing = ref(false)
const loading = ref(false)
const current = ref(0)
const actualDuration = ref(0)

const total = computed(() => (actualDuration.value > 0 ? actualDuration.value : props.duration ?? 0))
const pct = computed(() => (total.value > 0 ? Math.min(100, (current.value / total.value) * 100) : 0))

function fmtSec(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}:${String(r).padStart(2, '0')}`
}

watch(
  () => props.src,
  () => {
    if (audioEl.value && !audioEl.value.paused) audioEl.value.pause()
    activated.value = false
    playing.value = false
    loading.value = false
    current.value = 0
    actualDuration.value = 0
  },
)

async function ensureLoadedAndPlay() {
  const el = audioEl.value
  if (!el) return
  if (!activated.value) {
    activated.value = true
    el.src = props.src
  }
  loading.value = el.readyState < 2
  try {
    await el.play()
  } catch {
    playing.value = false
    loading.value = false
  }
}

function toggle() {
  const el = audioEl.value
  if (!el) return
  if (playing.value) {
    el.pause()
  } else {
    void ensureLoadedAndPlay()
  }
}

function playFromStart() {
  const el = audioEl.value
  if (!el) return
  current.value = 0
  if (activated.value) el.currentTime = 0
  void ensureLoadedAndPlay()
}

function seek(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  current.value = val
  const el = audioEl.value
  if (!el) return
  if (!activated.value) {
    activated.value = true
    el.src = props.src
    el.addEventListener(
      'loadedmetadata',
      () => {
        el.currentTime = val
      },
      { once: true },
    )
    return
  }
  el.currentTime = val
}

function onPlay() {
  playing.value = true
  loading.value = false
  if (audioEl.value) onAudioPlay(audioEl.value)
  emit('play')
}

function onPause() {
  playing.value = false
  loading.value = false
}

function onLoadedMetadata() {
  if (audioEl.value && Number.isFinite(audioEl.value.duration)) {
    actualDuration.value = audioEl.value.duration
  }
}

function onTimeUpdate() {
  if (audioEl.value) current.value = audioEl.value.currentTime
}

function onEnded() {
  playing.value = false
  loading.value = false
  current.value = 0
  emit('ended')
}

onBeforeUnmount(() => {
  if (audioEl.value) {
    audioEl.value.pause()
    onAudioRelease(audioEl.value)
  }
})

defineExpose({ play: playFromStart, toggle })
</script>

<template>
  <div class="player" :class="{ compact, playing }">
    <button
      type="button"
      class="play-btn"
      :aria-label="playing ? '暂停' : '播放'"
      :title="playing ? '暂停' : '播放'"
      @click="toggle"
    >
      <span v-if="loading" class="spinner" aria-hidden="true" />
      <svg v-else-if="playing" viewBox="0 0 16 16" width="12" height="12" fill="currentColor" aria-hidden="true">
        <rect x="3" y="2.5" width="3.5" height="11" rx="1" />
        <rect x="9.5" y="2.5" width="3.5" height="11" rx="1" />
      </svg>
      <svg v-else viewBox="0 0 16 16" width="12" height="12" fill="currentColor" aria-hidden="true">
        <path d="M4.5 2.7a.7.7 0 0 1 1.06-.6l8.2 5.3a.7.7 0 0 1 0 1.2l-8.2 5.3a.7.7 0 0 1-1.06-.6V2.7Z" />
      </svg>
    </button>

    <div class="track-wrap">
      <div class="track" aria-hidden="true">
        <div class="fill" :style="{ width: pct + '%' }" />
      </div>
      <input
        type="range"
        class="scrubber"
        min="0"
        :max="total || 1"
        step="0.05"
        :value="current"
        aria-label="播放进度"
        @input="seek"
      />
    </div>

    <span class="time mono">{{ fmtSec(current) }} / {{ fmtSec(total) }}</span>

    <audio
      ref="audioEl"
      preload="none"
      @play="onPlay"
      @pause="onPause"
      @waiting="loading = true"
      @playing="loading = false"
      @loadedmetadata="onLoadedMetadata"
      @timeupdate="onTimeUpdate"
      @ended="onEnded"
    />
  </div>
</template>

<style scoped>
.player {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  height: 36px;
  padding: 0 12px 0 6px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 999px;
  min-width: 220px;
  max-width: 100%;
  transition: border-color 0.15s;
}
.player:hover, .player.playing { border-color: var(--border-strong); }
.player.compact { height: 30px; padding: 0 10px 0 4px; gap: 8px; min-width: 185px; }

.play-btn {
  flex: none;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: var(--ink);
  color: var(--ink-contrast);
  display: grid;
  place-items: center;
  cursor: pointer;
  padding: 0;
  transition: opacity 0.15s, transform 0.05s;
}
.player.compact .play-btn { width: 22px; height: 22px; }
.play-btn:hover { opacity: 0.85; }
.play-btn:active { transform: scale(0.95); }

.spinner {
  width: 10px;
  height: 10px;
  border: 1.5px solid currentColor;
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

.track-wrap {
  position: relative;
  flex: 1;
  min-width: 64px;
  height: 20px;
  display: flex;
  align-items: center;
}
.track {
  width: 100%;
  height: 3px;
  border-radius: 2px;
  background: var(--border-strong);
  overflow: hidden;
}
.fill {
  height: 100%;
  background: var(--ink);
  border-radius: 2px;
  transition: width 0.08s linear;
}
.scrubber {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  padding: 0;
  opacity: 0;
  cursor: pointer;
  border: none;
}
.scrubber:focus-visible + .track,
.track-wrap:has(.scrubber:focus-visible) {
  box-shadow: var(--focus);
  border-radius: 4px;
}

.time {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  user-select: none;
}
</style>
