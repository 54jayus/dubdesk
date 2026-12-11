import assert from 'node:assert/strict'
import test from 'node:test'
import { needsGeneration, needsListening } from '../src/api/client.ts'
import { pinyinMarks, toneMark } from '../src/pinyin.ts'
import { buildPageRows } from '../src/pageRows.ts'
import { busySegmentIds, summarizeJobs } from '../src/jobs.ts'
import { projectStage } from '../src/projectStage.ts'
import { buildSegmentPieces } from '../src/segmentPieces.ts'

test('toneMark and pinyinMarks handle standard, v/u:, ou, iu/ui, neutral tone', () => {
  assert.equal(toneMark('chong2'), 'chóng')
  assert.equal(toneMark('tiao2'), 'tiáo')
  assert.equal(toneMark('lv4'), 'lǜ')
  assert.equal(toneMark('lu:3'), 'lǚ')
  assert.equal(toneMark('dou1'), 'dōu')
  assert.equal(toneMark('liu2'), 'liú')
  assert.equal(toneMark('gui4'), 'guì')
  assert.equal(toneMark('de5'), 'de')
  assert.equal(toneMark('raw'), 'raw')
  assert.equal(pinyinMarks('chong2 gen1'), 'chóng gēn')
})

test('buildSegmentPieces merges adjacent marks and handles extra/missing/changed diffs', () => {
  const pieces = buildSegmentPieces(
    '求重根的值',
    [{ kind: 'polyphone', start: 1, end: 2, text: '重', note: '多音字', pinyin: 'chong2', locks: [] }],
    [
      { type: 'extra', start: 0, end: 0, expected: '', heard: '嗯' },
      { type: 'changed', start: 1, end: 2, expected: '重', heard: '众' },
      { type: 'missing', start: 4, end: 5, expected: '值', heard: '' },
    ],
  )
  assert.deepEqual(pieces, [
    { text: '+嗯', cls: 'marker diff extra', title: '多读了「嗯」' },
    { text: '求', cls: '', title: '' },
    { text: '重', cls: 'marker diff marker hint-polyphone', title: '多音字\n听到「众」' },
    { text: '根的', cls: '', title: '' },
    { text: '值', cls: 'marker diff', title: '没读出来' },
  ])
})

test('buildSegmentPieces clamps out-of-range offsets safely', () => {
  const pieces = buildSegmentPieces(
    'AB',
    [{ kind: 'letters', start: -2, end: 10, text: 'AB', note: '字母', locks: [] }],
    [{ type: 'extra', start: 99, end: 99, expected: '', heard: 'C' }],
  )
  assert.deepEqual(pieces, [
    { text: 'AB', cls: 'marker hint-letters', title: '字母' },
    { text: '+C', cls: 'marker diff extra', title: '多读了「C」' },
  ])
})

test('needsListening detects review, unchecked, hints, and listening warnings', () => {
  const base = {
    id: 1,
    idx: 0,
    text: '测试',
    source_text: '测试',
    style: 'explanation',
    emotion: 'calm',
    speed: 1,
    pause_after_ms: 500,
    pronunciations: [],
    warnings: [],
    status: 'done',
    current_audio_id: 10,
    current_audio: null,
    qc_ack: false,
    qc_state: 'pass' as const,
    hints: [],
  }
  assert.equal(needsListening(base), false)
  assert.equal(needsListening({ ...base, current_audio_id: null, qc_state: 'review' }), false)
  assert.equal(needsListening({ ...base, qc_state: 'review' }), true)
  assert.equal(needsListening({ ...base, qc_state: 'unchecked' }), true)
  assert.equal(needsListening({ ...base, warnings: ['试听：AI 锁定读音'] }), true)
  // 标为听过、或改过待重新生成的，不再算待听
  assert.equal(needsListening({ ...base, qc_state: 'unchecked', qc_ack: true }), false)
  assert.equal(needsListening({ ...base, warnings: ['试听：AI 锁定读音'], audio_stale: true }), false)
  assert.equal(needsGeneration(base), false)
  assert.equal(needsGeneration({ ...base, audio_stale: true }), true)
  assert.equal(needsGeneration({ ...base, current_audio_id: null }), true)
  assert.equal(
    needsListening({
      ...base,
      hints: [{ kind: 'letters', start: 0, end: 1, text: 'A', note: '字母', locks: [] }],
    }),
    true,
  )
})

test('buildPageRows inserts page headers, counts listening segments, skips hidden pages', () => {
  const segs = [1, 2, 3, 4, 5].map((id) => ({ id, listen: id === 2 || id === 5 }))
  const sections = [
    { index: 1, label: '第 1 页', segment_ids: [1, 2] },
    { index: 3, label: '第 3 页', segment_ids: [3] },
    { index: 4, label: '第 4 页', segment_ids: [4, 5] },
  ]
  const need = (s: { listen: boolean }) => s.listen
  const rows = buildPageRows(segs, sections, segs, need)
  assert.deepEqual(rows.map((r) => r.key), ['page-1', 'seg-1', 'seg-2', 'page-3', 'seg-3', 'page-4', 'seg-4', 'seg-5'])
  const head = rows[0]
  assert.ok(head.kind === 'page' && head.total === 2 && head.listen === 1)

  // 只看需要试听的：第 3 页没有待听片段，分隔条不显示；计数仍按整页
  const filtered = buildPageRows(segs.filter(need), sections, segs, need)
  assert.deepEqual(filtered.map((r) => r.key), ['page-1', 'seg-2', 'page-4', 'seg-5'])
  const p4 = filtered[2]
  assert.ok(p4.kind === 'page' && p4.total === 2 && p4.listen === 1)

  // 没有页码标记：不插分隔条
  assert.deepEqual(buildPageRows(segs, [], segs, need).map((r) => r.kind), Array(5).fill('segment'))
})

test('busySegmentIds and summarizeJobs track several jobs at once', () => {
  const job = (id: number, status: string, items: [number, string][], extra = {}) =>
    ({ id, project_id: 1, status, force: false, total: items.length, done: 0, failed: 0, error: '', created_at: '', finished_at: null,
      eta_seconds: null, items: items.map(([segment_id, s], k) => ({ id: id * 10 + k, segment_id, status: s, error: '', audio_id: null, elapsed: null })), ...extra }) as never
  const batch = job(1, 'running', [[1, 'done'], [2, 'running'], [3, 'queued']], { done: 1, eta_seconds: 20 })
  const single = job(2, 'queued', [[5, 'queued']], { eta_seconds: 6 })
  const old = job(3, 'completed', [[7, 'done']], { done: 1 })
  assert.deepEqual([...busySegmentIds([batch, single, old])].sort(), [2, 3, 5])
  const sum = summarizeJobs([batch, single])!
  assert.equal(sum.status, 'running')
  assert.equal(sum.total, 4)
  assert.equal(sum.done, 1)
  assert.equal(sum.eta_seconds, 26)
  assert.equal(summarizeJobs([old])!.status, 'completed')
  assert.equal(summarizeJobs([]), null)
})

test('projectStage orders scripts by what is left to do', () => {
  const row = (o: object) => ({ segment_count: 10, done_count: 10, stale_count: 0, listen_count: 0, exported_at: null, ...o })
  assert.deepEqual(projectStage(row({ segment_count: 0, done_count: 0 })), { stage: 'empty', text: '未分段' })
  assert.deepEqual(projectStage(row({ done_count: 7, stale_count: 1 })), { stage: 'generate', text: '3 段未生成，1 段待重新生成' })
  assert.equal(projectStage(row({ listen_count: 2, exported_at: '2026-12-06T00:00:00Z' })).stage, 'listen')
  assert.equal(projectStage(row({})).stage, 'ready')
  assert.equal(projectStage(row({ exported_at: '2026-12-06T00:00:00Z' })).stage, 'exported')
})

test('groupView: duration format, next step in project order, reorder', async () => {
  const { fmtDuration, moveItem } = await import('../src/groupView.ts')
  const { nextStep } = await import('../src/projectStage.ts')
  assert.equal(fmtDuration(0), '')
  assert.equal(fmtDuration(null), '')
  assert.equal(fmtDuration(65.4), '1:05')
  assert.equal(fmtDuration(3725), '1:02:05')

  const doc = (id: number, extra: Record<string, unknown>) =>
    ({ id, title: `第${id}篇`, segment_count: 2, done_count: 2, stale_count: 0, listen_count: 0, exported_at: null, ...extra })
  assert.equal(nextStep([doc(1, {}), doc(2, { exported_at: '2026-01-01' })]), null)
  const step = nextStep([doc(1, {}), doc(2, { listen_count: 1 }), doc(3, { segment_count: 0, done_count: 0 })])
  assert.equal(step?.doc.id, 2)
  assert.equal(step?.text, '还剩 1 段待试听')
  assert.match(nextStep([doc(3, { segment_count: 0, done_count: 0 })])!.text, /还没分段/)

  const list = ['a', 'b', 'c']
  assert.deepEqual(moveItem(list, 0, 2), ['b', 'c', 'a'])
  assert.deepEqual(moveItem(list, 2, 0), ['c', 'a', 'b'])
  assert.equal(moveItem(list, 1, 1), list)
  assert.equal(moveItem(list, 0, 3), list)
})
