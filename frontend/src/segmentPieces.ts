import type { RiskHint } from './api/client'

export interface QCDiff {
  type: 'missing' | 'extra' | 'changed'
  start: number
  end: number
  expected: string
  heard: string
}

export interface Piece {
  text: string
  cls: string
  title: string
}

const DIFF_NOTES: Record<string, string> = {
  missing: '没读出来',
  changed: '读成了',
  extra: '多读了',
}

/** 朗读文本按字切开，合并相邻同类标记，标出风险提示（荧光笔下划线）和 ASR 差异（红底）。 */
export function buildSegmentPieces(text: string, hints: RiskHint[] = [], diffs: QCDiff[] = []): Piece[] {
  const marks = Array.from(text, () => ({ cls: new Set<string>(), notes: [] as string[] }))
  for (const h of hints) {
    const start = Math.max(0, h.start)
    const end = Math.min(text.length, h.end)
    for (let i = start; i < end; i++) {
      marks[i].cls.add(`marker hint-${h.kind}`)
      marks[i].notes.push(h.note)
    }
  }
  const extras = new Map<number, string>()
  for (const d of diffs) {
    if (d.type === 'extra') {
      const pos = Math.max(0, Math.min(text.length, d.start))
      extras.set(pos, (extras.get(pos) ?? '') + d.heard)
      continue
    }
    const start = Math.max(0, d.start)
    const end = Math.min(text.length, d.end)
    for (let i = start; i < end; i++) {
      marks[i].cls.add('marker diff')
      marks[i].notes.push(d.type === 'changed' ? `听到「${d.heard}」` : DIFF_NOTES[d.type])
    }
  }
  const out: Piece[] = []
  for (let i = 0; i <= text.length; i++) {
    const extra = extras.get(i)
    if (extra) out.push({ text: `+${extra}`, cls: 'marker diff extra', title: `多读了「${extra}」` })
    if (i === text.length) break
    const cls = [...marks[i].cls].sort().join(' ')
    const title = [...new Set(marks[i].notes)].join('\n')
    const last = out[out.length - 1]
    if (last && last.cls === cls && last.title === title) last.text += text[i]
    else out.push({ text: text[i], cls, title })
  }
  return out
}
