import type { TripFormDraft } from './tripDraft'

export function travelDefaults(value: Partial<TripFormDraft> | null) {
  if (!value) return null
  const { transportation, accommodation, preferences, daily_start_time, daily_end_time, buffer_minutes } = value
  const clock = /^(?:[01]\d|2[0-3]):[0-5]\d$/
  if (!transportation || !['公共交通','自驾','步行','混合'].includes(transportation) ||
      !accommodation || !['经济型酒店','舒适型酒店','豪华酒店','民宿'].includes(accommodation) ||
      !daily_start_time || !daily_end_time || !clock.test(daily_start_time) || !clock.test(daily_end_time) ||
      daily_start_time >= daily_end_time || buffer_minutes == null || !Number.isInteger(buffer_minutes) ||
      buffer_minutes < 0 || buffer_minutes > 60 || !Array.isArray(preferences) ||
      !preferences.every(p => typeof p === 'string' && p.length <= 40)) return null
  return { transportation, accommodation, preferences: [...preferences], daily_start_time, daily_end_time, buffer_minutes }
}
