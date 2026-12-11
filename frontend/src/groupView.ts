/** 时长：65 → 1:05，3725 → 1:02:05；没有时长时为空串 */
export function fmtDuration(seconds: number | null | undefined): string {
  const s = Math.round(seconds ?? 0)
  if (s <= 0) return ''
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

/** 修改时间：今天显示时刻，一周内显示几天前，再早显示日期 */
export function fmtWhen(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return ''
  const d = new Date(iso)
  const days = Math.floor((now - d.getTime()) / 86400000)
  if (days < 1) return d.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit' })
  if (days < 7) return `${days} 天前`
  return d.toLocaleDateString('zh-CN')
}

/** 把第 from 项挪到第 to 项的位置（拖动排序、上移下移用），返回新数组 */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list
  const out = list.slice()
  const [x] = out.splice(from, 1)
  out.splice(to, 0, x)
  return out
}
