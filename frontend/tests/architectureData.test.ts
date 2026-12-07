// 「原理与架构」页的内容是手写的说明文字。这里把其中能对照代码核实的部分逐项核对，
// 代码改了而页面没跟上时，测试会失败，提醒同步更新 src/data/architectureData.ts。
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  ARCH_NODES,
  DB_TABLES,
  DEFAULT_RETRY,
  ENTRY_MODES,
  QC_LAYERS,
  TECH_GROUPS,
  WORKFLOW_STEPS,
  retryLabel,
} from '../src/data/architectureData.ts'

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const read = (rel: string) => readFileSync(resolve(REPO, rel), 'utf8')

test('every codePath on the page points at an existing file or folder', () => {
  const paths = [
    ...WORKFLOW_STEPS.map((s) => s.codePath),
    ...Object.values(ARCH_NODES).map((n) => n.codePath),
    ...QC_LAYERS.map((l) => l.codePath),
  ]
  for (const raw of paths) {
    // 一个 codePath 里可能用「·」或逗号列多个路径，括号里是说明
    for (const part of raw.split(/[·,，]/)) {
      const p = part.replace(/[（(].*$/, '').trim().split(' ')[0]!
      if (!p) continue
      assert.ok(existsSync(resolve(REPO, p)), `codePath not found: ${p} (from "${raw}")`)
    }
  }
})

test('every routeTo targets a route that exists, with a settings tab that exists', () => {
  const routes = new Set([...read('frontend/src/router.ts').matchAll(/name: '(\w+)'/g)].map((m) => m[1]))
  const tabs = new Set([...read('frontend/src/pages/SettingsPage.vue').matchAll(/\{ id: '(\w+)', label:/g)].map((m) => m[1]))
  const targets = [
    ...WORKFLOW_STEPS.map((s) => s.routeTo),
    ...ENTRY_MODES.map((e) => e.routeTo),
    ...Object.values(ARCH_NODES).map((n) => n.routeTo),
  ].filter((r) => r !== undefined)
  for (const r of targets) {
    assert.ok(routes.has(r.name), `unknown route: ${r.name}`)
    if (r.name === 'settings' && r.query?.tab) assert.ok(tabs.has(r.query.tab), `unknown settings tab: ${r.query.tab}`)
  }
})

test('DB_TABLES lists real tables and real columns', () => {
  const models = read('backend/app/models/__init__.py')
  const columns = new Map<string, Set<string>>()
  for (const block of models.split(/\nclass /)) {
    const table = block.match(/__tablename__ = "(\w+)"/)?.[1]
    if (!table) continue
    columns.set(table, new Set([...block.matchAll(/^\s+(\w+): Mapped/gm)].map((m) => m[1]!)))
  }
  for (const t of DB_TABLES) {
    const names = t.name.split('/').map((s) => s.trim())
    for (const n of names) assert.ok(columns.has(n), `unknown table: ${n}`)
    const known = new Set(names.flatMap((n) => [...columns.get(n)!]))
    for (const f of t.keyFields.split('·')) {
      const field = f.replace(/\(.*\)/, '').trim()
      assert.ok(known.has(field), `${t.name} has no column ${field}`)
    }
  }
})

test('listed frontend versions match package.json', () => {
  const pkg = JSON.parse(read('frontend/package.json')) as Record<string, Record<string, string>>
  const deps = { ...pkg.dependencies, ...pkg.devDependencies }
  const byName: Record<string, string> = {
    'Vue 3': 'vue',
    TypeScript: 'typescript',
    Vite: 'vite',
    'Vue Router': 'vue-router',
    'openapi-typescript': 'openapi-typescript',
  }
  for (const g of TECH_GROUPS) {
    for (const it of g.items) {
      const dep = byName[it.name]
      if (!dep || !it.version) continue
      assert.ok(deps[dep]?.startsWith(it.version), `${it.name}: page says ${it.version}, package.json has ${deps[dep]}`)
    }
  }
})

test('listed backend versions match requirements.txt', () => {
  const req = new Map(
    read('backend/requirements.txt')
      .split(/\r?\n/)
      .map((l) => l.match(/^([\w-]+)(?:\[[^\]]*\])?(>=[\d.]+)/))
      .filter((m) => m !== null)
      .map((m) => [m[1]!.toLowerCase(), m[2]!]),
  )
  const byName: Record<string, string> = {
    'Python 3.12 + FastAPI': 'fastapi',
    'Pydantic v2': 'pydantic',
    'SQLAlchemy 2.0 + SQLite': 'sqlalchemy',
    Uvicorn: 'uvicorn',
    'MCP Python SDK': 'mcp',
    httpx: 'httpx',
    'WeTextProcessing (wetext)': 'wetext',
    g2pM: 'g2pm',
    pypinyin: 'pypinyin',
    NumPy: 'numpy',
  }
  for (const g of TECH_GROUPS) {
    for (const it of g.items) {
      const dep = byName[it.name]
      if (!dep || !it.version) continue
      assert.equal(it.version, req.get(dep), `${it.name}: page says ${it.version}, requirements.txt has ${req.get(dep)}`)
    }
  }
})

test('retry defaults match backend config, and the label follows settings', () => {
  const cfg = read('backend/app/core/config.py')
  assert.equal(Number(cfg.match(/qc_max_retries: int = (\d+)/)?.[1]), DEFAULT_RETRY.qc_max_retries)
  assert.equal(cfg.match(/qc_auto_retry: bool = (\w+)/)?.[1], DEFAULT_RETRY.qc_auto_retry ? 'True' : 'False')

  assert.match(retryLabel(null), /默认≤3 次/)
  assert.match(retryLabel({ qc_auto_retry: true, qc_max_retries: 5 }), /≤5 次/)
  assert.doesNotMatch(retryLabel({ qc_auto_retry: true, qc_max_retries: 5 }), /默认/)
  assert.match(retryLabel({ qc_auto_retry: false, qc_max_retries: 3 }, true), /已关闭/)
})
