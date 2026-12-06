import assert from 'node:assert/strict'
import test from 'node:test'
import { needsListening } from '../src/api/client.ts'
import { pinyinMarks, toneMark } from '../src/pinyin.ts'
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
  assert.equal(
    needsListening({
      ...base,
      hints: [{ kind: 'letters', start: 0, end: 1, text: 'A', note: '字母', locks: [] }],
    }),
    true,
  )
})
