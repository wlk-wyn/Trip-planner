import { computed, onBeforeUnmount, ref } from 'vue'

const media = window.matchMedia('(prefers-reduced-motion: reduce)')
const reduced = ref(media.matches)
const enabled = computed(() => !reduced.value)

/** The shell and day switcher follow the same system motion setting. */
export function useMotionPreference() {
  return { enabled }
}

/** The application shell owns the listeners, rather than every page. */
export function syncMotionPreference() {
  const onMedia = (event: MediaQueryListEvent) => { reduced.value = event.matches }
  media.addEventListener('change', onMedia)
  onBeforeUnmount(() => media.removeEventListener('change', onMedia))
}
