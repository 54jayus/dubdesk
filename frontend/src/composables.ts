import { onBeforeUnmount } from 'vue'

export interface PollingOptions {
  /** 立即触发一次 */
  immediate?: boolean
  /** 页面切到后台时暂停，回到前台时自动恢复 */
  pauseWhenHidden?: boolean
}

/**
 * 串行防重入轮询：等上一次请求结束后再排下一次定时器，避免慢请求导致并发堆积。
 * 组件卸载时自动停止并清理事件监听。
 */
export function usePolling(fn: () => Promise<void> | void, intervalMs: number, opts: PollingOptions = {}) {
  const { immediate = false, pauseWhenHidden = true } = opts
  let timer: number | undefined
  let active = false
  let running = false

  function clear() {
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timer = undefined
    }
  }

  function schedule() {
    clear()
    if (!active) return
    if (pauseWhenHidden && document.hidden) return
    timer = window.setTimeout(() => {
      void tick()
    }, intervalMs)
  }

  async function tick() {
    if (!active || running) return
    if (pauseWhenHidden && document.hidden) return
    running = true
    try {
      await fn()
    } finally {
      running = false
      schedule()
    }
  }

  function onVisibility() {
    if (!active || !pauseWhenHidden) return
    if (document.hidden) clear()
    else void tick()
  }

  function start() {
    if (active) {
      schedule()
      return
    }
    active = true
    if (pauseWhenHidden) document.addEventListener('visibilitychange', onVisibility)
    if (immediate) void tick()
    else schedule()
  }

  function stop() {
    active = false
    clear()
    if (pauseWhenHidden) document.removeEventListener('visibilitychange', onVisibility)
  }

  function trigger() {
    if (!active) return
    clear()
    void tick()
  }

  onBeforeUnmount(stop)

  return { start, stop, trigger }
}
