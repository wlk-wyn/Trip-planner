import type { AdmissionStatus } from '@/types/admission'

/** Unknown data, older API responses and other dates never imply free or no reservation. */
export function admissionLabels(value?: AdmissionStatus | null, visitDate?: string) {
  const status = value && visitDate === value.visit_date ? value : null
  return {
    ticket: status?.ticket === 'free' ? '免费（常规参考）' : status?.ticket === 'paid' ? '收费（常规参考）' : '待核实',
    reservation: status?.reservation === 'required' ? '需要（常规参考）' : status?.reservation === 'not_required' ? '无需（常规参考）' : '待核实',
  }
}
