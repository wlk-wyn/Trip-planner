import type { SavedTrip } from '../types'

// Single-use transfer between the planning screen and its immediate navigation.
let pending: { trip: SavedTrip; owner: string; expires: number } | undefined
export function stageFreshPlan(trip: SavedTrip, owner: string) {
  pending = { trip, owner, expires: performance.now() + 5000 }
}

export function takeFreshPlan(id: string, owner: string) {
  const item = pending
  pending = undefined
  if (item && item.owner === owner && item.trip.id === id && performance.now() < item.expires) return item.trip
}
