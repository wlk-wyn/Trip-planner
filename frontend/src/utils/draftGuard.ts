import { onUnmounted, ref, watch, type Ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'

export function preventDraftUnload(event: Pick<BeforeUnloadEvent, 'preventDefault' | 'returnValue'>) {
  event.preventDefault()
  event.returnValue = ''
}

/** Page-local work is discarded only after an explicit choice. No draft or credentials are stored. */
export function useDraftGuard(protectedWork: Ref<boolean>, saving: Ref<boolean>) {
  const open = ref(false)
  let decision: Promise<boolean> | null = null
  let resolveDecision: ((allow: boolean) => void) | null = null
  function decide(allow: boolean) {
    open.value = false
    resolveDecision?.(allow)
    resolveDecision = null
    decision = null
  }
  onBeforeRouteLeave(() => {
    if (!protectedWork.value) return true
    if (!decision) decision = new Promise<boolean>(resolve => {
      resolveDecision = resolve
      open.value = true
    })
    return decision
  })
  // Attach only while there is work to protect, so ordinary reading keeps native navigation behavior.
  watch(protectedWork, active => {
    if (active) window.addEventListener('beforeunload', preventDraftUnload)
    else window.removeEventListener('beforeunload', preventDraftUnload)
    if (!active) decide(false)
  }, { immediate: true, flush: 'sync' })
  // A pending save cannot be safely abandoned through this dialog; its outcome may still arrive.
  function leave() { if (!saving.value) decide(true) }
  onUnmounted(() => { window.removeEventListener('beforeunload', preventDraftUnload); decide(false) })
  return { open, stay: () => decide(false), leave }
}
