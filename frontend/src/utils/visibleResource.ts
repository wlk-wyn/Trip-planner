/** Share concurrent requests, and never apply a late resource to a hidden or disposed view. */
export function visibleResource<T>(visible: () => boolean, load: () => Promise<T>, apply: (value: T) => void) {
  let disposed = false
  let pending: Promise<void> | null = null
  function request(): Promise<void> {
    if (disposed || !visible()) return Promise.resolve()
    if (pending) return pending
    pending = Promise.resolve().then(async () => {
      if (disposed || !visible()) return
      const value = await load()
      if (!disposed && visible()) apply(value)
    }).finally(() => { pending = null })
    return pending
  }
  return { request, dispose() { disposed = true } }
}
