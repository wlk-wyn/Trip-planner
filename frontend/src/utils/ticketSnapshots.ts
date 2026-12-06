import type { TicketQueryResult } from '../services/trips'

const storageKey = 'travel.ticketQuotes.v1'
type Entry = [string, TicketQueryResult]

function entries(): Entry[] {
  try {
    const data = JSON.parse(sessionStorage.getItem(storageKey) || '[]')
    return Array.isArray(data) ? data.filter(entry => Array.isArray(entry) && typeof entry[1]?.content === 'string' && Number.isFinite(Date.parse(entry[1].queried_at))) : []
  } catch { return [] }
}

export function lastQuote(key: string) {
  return entries().find(([id]) => id === key)?.[1] ?? null
}

export function rememberQuote(key: string, quote: TicketQueryResult) {
  const recent = entries().filter(([id]) => id !== key)
  recent.unshift([key, { ...quote, cached: true }])
  try { sessionStorage.setItem(storageKey, JSON.stringify(recent.slice(0, 8))) }
  catch {
    try { sessionStorage.setItem(storageKey, JSON.stringify(recent.slice(0, 1))) } catch { /* Storage may be disabled. */ }
  }
}
