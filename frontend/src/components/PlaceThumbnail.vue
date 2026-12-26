<template>
  <span ref="frame" class="place-thumbnail" :class="variant" :title="src ? '地点参考照片' : undefined">
    <img v-if="src" :class="{ loaded }" :src="src" :alt="alt || ''" decoding="async" referrerpolicy="no-referrer" @load="loaded = true" @error="src = ''; loaded = false" />
    <span v-if="variant && loaded" class="photo-caption">配图示意</span>
    <span v-if="!src && complete">暂无照片</span>
  </span>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'

const props = defineProps<{ image?: string; load: () => Promise<string | null>; variant?: 'attraction' | 'meal'; alt?: string }>()
const frame = ref<HTMLElement | null>(null)
const src = ref('')
const complete = ref(false)
const loaded = ref(false)
let observer: IntersectionObserver | undefined
let disposed = false

async function loadPhoto() {
  observer?.disconnect()
  const image = props.image || await props.load().catch(() => null)
  if (disposed) return
  src.value = image || ''
  complete.value = true
}

onMounted(() => {
  if (typeof IntersectionObserver === 'undefined' || !frame.value) {
    void loadPhoto()
    return
  }
  observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) void loadPhoto()
  }, { rootMargin: '120px 0px' })
  observer.observe(frame.value)
})
onUnmounted(() => {
  disposed = true
  observer?.disconnect()
})
</script>

<style scoped>
.place-thumbnail { display: grid; place-items: center; width: 66px; height: 48px; flex: none; overflow: hidden; border-radius: 7px; background: var(--color-subtle); color: var(--color-muted); font-size: 10px; }
.place-thumbnail img { width: 100%; height: 100%; object-fit: cover; opacity: 0; }
.place-thumbnail img.loaded { opacity: 1; }
@media (prefers-reduced-motion: no-preference) {
  .place-thumbnail img { transition: opacity .22s ease; }
}
@media (max-width: 640px) { .place-thumbnail { width: 52px; height: 42px; } }
.place-thumbnail.attraction, .place-thumbnail.meal { position: relative; width: 100%; border-radius: 0; font-size: 13px; }
.place-thumbnail.attraction { height: 180px; }
.place-thumbnail.meal { height: 160px; }
.photo-caption { position: absolute; right: 9px; bottom: 9px; padding: 3px 7px; border-radius: 6px; background: #182522c9; color: #fff; font-size: 10px; }
</style>
