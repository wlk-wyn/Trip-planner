import type { TicketQueryResult, TicketQueryState } from '../services/trips'
import { awaitTicketQuery } from './ticketQuery.ts'
import { recordLatency } from './latency.ts'
import { rememberQuote } from './ticketSnapshots.ts'

export type QuoteArgs = readonly [trip: string, version: number, day: string, item: string, visit: string]
export const quoteKey = (args: QuoteArgs, name: string) => JSON.stringify([...args, name])
export type QuoteUpdate = (args: QuoteArgs, name: string, state: 'pending' | 'failed' | TicketQueryResult) => void

export function quoteJobs(active: (args: QuoteArgs) => boolean, update: QuoteUpdate) {
  type Job = {
    task: Promise<TicketQueryResult | null>
    progress: (s: number) => void
    connection: (recovering: boolean) => void
    elapsed: number
    recovering: boolean
  }
  const jobs = new Map<string, Job>()
  function run(args: QuoteArgs, name: string, start: () => Promise<TicketQueryState>,
               read: (wait: boolean) => Promise<TicketQueryState>, progress: (s: number) => void,
               connection: (recovering: boolean) => void, mode: 'quote' | 'refresh' | 'resume' = 'quote') {
    const key = quoteKey(args, name)
    const existing = jobs.get(key)
    if (existing) {
      existing.progress = progress
      existing.connection = connection
      progress(existing.elapsed)
      connection(existing.recovering)
      return existing.task
    }
    update(args, name, 'pending')
    const started = performance.now()
    let polled = false
    const task = awaitTicketQuery(start, wait => {
      polled = true
      return read(wait)
    }, () => active(args),
      seconds => { job.elapsed = seconds; job.progress(seconds) }, undefined,
      value => { job.recovering = value; job.connection(value) })
      .then(result => {
        if (!result || !active(args)) return null
        if (result.version !== args[1] || result.item_id !== args[3] || result.visit_date !== args[4] ||
            result.name !== name || !Number.isFinite(Date.parse(result.queried_at))) {
          throw new Error('行程或查询日期已变化，请重新查询')
        }
        if (mode !== 'resume') recordLatency(!polled && result.cached ? 'cached' : mode, performance.now() - started)
        rememberQuote(key, result)
        update(args, name, result)
        return result
      }).catch(error => {
        if (active(args)) update(args, name, 'failed')
        throw error
      }).finally(() => jobs.delete(key))
    const job: Job = { task, progress, connection, elapsed: 0, recovering: false }
    jobs.set(key, job)
    return task
  }
  return { run, pending: (key: string) => jobs.has(key) }
}
