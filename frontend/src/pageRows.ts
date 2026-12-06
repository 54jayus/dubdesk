/** 片段列表按页分组：在每页第一个可见片段前插入「第 N 页」分隔条。 */

export interface PageSection {
  index: number
  label: string
  segment_ids: number[]
}

export interface PageHeader {
  kind: 'page'
  key: string
  section: PageSection
  /** 这一页共几段（不受筛选影响） */
  total: number
  /** 这一页有几段需要试听 */
  listen: number
}

export interface SegmentRow<T> {
  kind: 'segment'
  key: string
  segment: T
}

export type PageRow<T> = PageHeader | SegmentRow<T>

/**
 * visible：筛选后要显示的片段（保持原顺序）；all：全部片段，用来数每页的段数和待听数。
 * 没有页码标记时不插分隔条；筛选后整页都不可见的页，分隔条也不显示。
 */
export function buildPageRows<T extends { id: number }>(
  visible: T[],
  sections: PageSection[],
  all: T[],
  needsListening: (s: T) => boolean,
): PageRow<T>[] {
  const pageOf = sectionOfSegment(sections)
  const byId = new Map(all.map((s) => [s.id, s]))
  const rows: PageRow<T>[] = []
  let current: number | undefined
  for (const seg of visible) {
    const sec = pageOf.get(seg.id)
    if (sec && sec.index !== current) {
      current = sec.index
      const members = sec.segment_ids.map((id) => byId.get(id)).filter((s): s is T => !!s)
      rows.push({
        kind: 'page',
        key: `page-${sec.index}`,
        section: sec,
        total: members.length,
        listen: members.filter(needsListening).length,
      })
    }
    rows.push({ kind: 'segment', key: `seg-${seg.id}`, segment: seg })
  }
  return rows
}

export function sectionOfSegment(sections: PageSection[]): Map<number, PageSection> {
  const out = new Map<number, PageSection>()
  for (const sec of sections) for (const id of sec.segment_ids) out.set(id, sec)
  return out
}
