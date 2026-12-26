import axios from 'axios'
import { httpFailure } from '@/utils/httpResponse'
import type { ChatTurn, TripIntakeResponse } from '@/types'

// The public Pages site serves static assets; its API runs separately on Render.
// Other hosts, including local Vite and reverse-proxied deployments, keep same-origin requests.
const pagesApiOrigin = typeof window !== 'undefined' && window.location.hostname === 'trip-planner-5us.pages.dev'
  ? 'https://trip-planner-backend-lhok.onrender.com'
  : ''
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL?.trim() || pagesApiOrigin).replace(/\/$/, '')

export const apiUrl = (path: string): string => `${API_BASE_URL}/${path.replace(/^\//, '')}`

export async function interpretTripIdea(history: ChatTurn[]): Promise<TripIntakeResponse> {
  try {
    const response = await axios.post<TripIntakeResponse>(apiUrl('/api/trip/intake'), { history }, { timeout: 45000 })
    return response.data
  } catch (error) {
    if (!axios.isAxiosError(error)) throw error
    if (error.response) {
      const { status, data, headers } = error.response
      throw httpFailure(status, data?.detail, headers['retry-after'])
    }
    if (error.code === 'ECONNABORTED') throw new Error('理解需求用时较长，请重试')
    throw new Error('无法连接规划服务，请检查本地后端是否运行')
  }
}
