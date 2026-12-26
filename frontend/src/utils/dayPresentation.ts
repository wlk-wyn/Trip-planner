import type { TripPlan } from '@/types'
import { endpointCoordinates } from './routingPoints'

export const visibleMeals = (day: TripPlan['days'][number]) => day.meals.filter(meal => (meal.restaurant || meal.name || '').trim())
export const dayFlow = (day: TripPlan['days'][number]) => {
  const stops: { type: string; kicker: string; label: string; image?: string }[] = []
  const meal = (type: string) => visibleMeals(day).find(item => item.type === type)
  const addMeal = (type: string, kicker: string) => {
    const item = meal(type)
    if (item) stops.push({ type: 'meal', kicker, label: item.restaurant || item.name, image: item.image_url })
  }
  addMeal('breakfast', '早餐')
  const lunchAfter = Math.ceil(day.attractions.length / 2)
  day.attractions.forEach((item, index) => {
    stops.push({ type: 'attraction', kicker: `景点 ${index + 1}`, label: item.name, image: item.image_url })
    if (index + 1 === lunchAfter) addMeal('lunch', '午餐')
  })
  addMeal('dinner', '晚餐')
  return stops
}

export const dayFare = (day: TripPlan['days'][number]) => Math.round((day.schedule?.segments || []).reduce((total, segment) => total + (segment.fare ?? 0), 0) * 10) / 10

/**
 * Draw each queried segment along its real Amap path: rides solid, walks dashed.
 * Segments without a stored path fall back to a faint straight line that only shows order.
 */
export function drawDayRoutes(map: any, AMap: any, day: TripPlan['days'][number], stops: ReturnType<typeof orderedStops>) {
  const segments = day.schedule?.segments || []
  const byId: Record<string, [number, number]> = {}
  for (const stop of stops) {
    const id = stop.place.item_id || ''
    byId[id] = byId[`${id}-start`] = byId[`${id}-end`] = [stop.place.location.longitude, stop.place.location.latitude]
  }
  const straight = (path: [number, number][]) => map.add(new AMap.Polyline({ path, strokeColor: '#1f1f1f', strokeWeight: 2, strokeOpacity: 0.35, strokeStyle: 'dashed' }))
  if (!segments.length) {
    if (stops.length > 1) straight(stops.map(stop => [stop.place.location.longitude, stop.place.location.latitude]))
    return
  }
  for (const segment of segments) {
    const path = (segment.polyline || '').split(';').map(point => point.split(',').map(Number) as [number, number]).filter(p => p.length === 2 && p.every(Number.isFinite))
    if (segment.status === 'verified' && path.length > 1) {
      const ride = segment.legs?.some(leg => leg.kind === 'subway' || leg.kind === 'bus' || leg.kind === 'rail')
      map.add(new AMap.Polyline({ path, strokeColor: ride ? '#2563eb' : '#6b7280', strokeWeight: ride ? 5 : 4, strokeOpacity: 0.85,
        strokeStyle: ride ? 'solid' : 'dashed', showDir: !!ride, lineJoin: 'round' }))
      continue
    }
    const from = endpointCoordinates(segment.from_endpoint) || byId[segment.from_id || ''], to = endpointCoordinates(segment.to_endpoint) || byId[segment.to_id || '']
    if (from && to) straight([from, to])
  }
}

/** Stops of one day in visit order: the checked timeline when present, else attractions. */
export function orderedStops(day: TripPlan['days'][number]) {
  const places: Record<string, { place: any; kind: 'attraction' | 'meal' | 'hotel' }> = {}
  day.attractions.forEach((place, index) => { places[place.item_id || ''] = places[`attraction-${index}`] = { place, kind: 'attraction' } })
  day.meals.forEach((place, index) => { places[place.item_id || ''] = places[`meal-${index}`] = places[place.type] = { place, kind: 'meal' } })
  if (day.hotel) places[day.hotel.item_id || ''] = places.hotel = { place: day.hotel, kind: 'hotel' }
  const items = day.schedule?.items || []
  const ordered = items.length
    ? items.filter(item => !item.id.endsWith('-end')).map(item => { const stop = places[item.id.replace(/-start$/, '')]; return stop ? { ...stop, timelineId: item.id } : null }).filter((stop): stop is NonNullable<typeof stop> => !!stop)
    : day.attractions.map(place => ({ place, kind: 'attraction' as const }))
  return ordered.filter(stop => stop.place.location?.longitude && stop.place.location?.latitude)
}
