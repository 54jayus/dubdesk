import type { Job } from './api/client'

const ACTIVE = ['queued', 'running']

export const isJobActive = (j: Pick<Job, 'status'>) => ACTIVE.includes(j.status)

/** 正在排队或生成的片段：只锁这些，其他片段照常编辑、单独重新生成 */
export function busySegmentIds(jobs: Job[]): Set<number> {
  const ids = new Set<number>()
  for (const j of jobs) {
    if (!isJobActive(j)) continue
    for (const i of j.items) if (ACTIVE.includes(i.status)) ids.add(i.segment_id)
  }
  return ids
}

export interface JobSummary {
  status: string
  done: number
  failed: number
  total: number
  eta_seconds: number | null
  error: string
}

/** 把同时在跑的几个任务合成一条进度（工具栏只显示一条进度条） */
export function summarizeJobs(jobs: Job[]): JobSummary | null {
  if (!jobs.length) return null
  const active = jobs.filter(isJobActive)
  const etas = active.map((j) => j.eta_seconds).filter((s): s is number => s != null)
  return {
    status: active.some((j) => j.status === 'running') ? 'running' : active.length ? 'queued' : jobs[jobs.length - 1].status,
    done: jobs.reduce((n, j) => n + j.done, 0),
    failed: jobs.reduce((n, j) => n + j.failed, 0),
    total: jobs.reduce((n, j) => n + j.total, 0),
    // 任务按顺序执行，总剩余时间是各任务之和
    eta_seconds: etas.length ? etas.reduce((a, b) => a + b, 0) : null,
    error: [...new Set(jobs.map((j) => j.error).filter(Boolean))].join('；'),
  }
}
