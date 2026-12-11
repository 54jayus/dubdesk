import type { ProjectListItem } from './api/client'

export type Stage = 'empty' | 'generate' | 'listen' | 'ready' | 'exported'

/** 文稿列表的筛选项，按做课的先后顺序 */
export const STAGES: { key: Stage; label: string; hint: string }[] = [
  { key: 'empty', label: '未分段', hint: '还没预处理成片段' },
  { key: 'generate', label: '待生成', hint: '有片段还没生成，或改过待重新生成' },
  { key: 'listen', label: '待试听', hint: '都生成了，还有片段需要试听' },
  { key: 'ready', label: '可导出', hint: '都生成并听过了，还没导出' },
  { key: 'exported', label: '已导出', hint: '导出过，之后没有待生成、待试听的片段' },
]

type Row = Pick<ProjectListItem, 'segment_count' | 'done_count' | 'stale_count' | 'listen_count' | 'exported_at'>

/** 一篇文稿做到哪一步了，以及列表里显示的一句话 */
export function projectStage(p: Row): { stage: Stage; text: string } {
  const total = p.segment_count ?? 0
  if (!total) return { stage: 'empty', text: '未分段' }
  const missing = total - (p.done_count ?? 0)
  const stale = p.stale_count ?? 0
  if (missing || stale) {
    const parts = [missing && `${missing} 段未生成`, stale && `${stale} 段待重新生成`].filter(Boolean)
    return { stage: 'generate', text: parts.join('，') }
  }
  const listen = p.listen_count ?? 0
  if (listen) return { stage: 'listen', text: `还剩 ${listen} 段待试听` }
  if (p.exported_at) return { stage: 'exported', text: '已导出' }
  return { stage: 'ready', text: `${total} 段 · 可导出` }
}

/** 项目的下一步：按项目里的顺序，第一篇还没做完的文稿（未分段、待生成、待试听）；都做完了为 null */
export function nextStep<T extends Row & Pick<ProjectListItem, 'id' | 'title'>>(docs: T[]): { doc: T; text: string } | null {
  for (const doc of docs) {
    const { stage, text } = projectStage(doc)
    if (stage === 'empty') return { doc, text: '还没分段，先粘贴原文预处理' }
    if (stage === 'generate' || stage === 'listen') return { doc, text }
  }
  return null
}
