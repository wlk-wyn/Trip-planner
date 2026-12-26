import type { SavedTrip } from '../types'

// A fresh completed run contains the committed snapshot. Restored runs must
// still reload the trip, since other versions may have been saved since then.
export function chatSnapshot(result: SavedTrip, id: string, version: number, prompt: string) {
  if (result.id !== id || !Number.isInteger(result.version) ||
      (result.version !== version && result.version !== version + 1) ||
      !result.request || !result.plan?.days?.length || !Array.isArray(result.chat)) return null
  const [question, answer] = result.chat.slice(-2)
  if (question?.role !== 'user' || question.content !== prompt || answer?.role !== 'assistant') return null
  return { ...result, chat: result.chat.slice(-20) }
}
