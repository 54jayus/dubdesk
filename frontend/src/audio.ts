/** 全局音频播放协调：保证同一时间只播放一个 <audio>，避免试听多个片段时叠音。 */
let current: HTMLAudioElement | null = null

export function onAudioPlay(el: HTMLAudioElement) {
  if (current && current !== el && !current.paused) {
    current.pause()
  }
  current = el
}

export function onAudioRelease(el: HTMLAudioElement) {
  if (current === el) current = null
}
