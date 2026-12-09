/**
 * Picks up a new deploy in a tab that stayed open across it. Nuxt's own check polls
 * hourly and only reloads on the next in-app navigation; the terminal never navigates.
 *
 * When the tab becomes visible, is restored from the back/forward cache, gains focus,
 * and every five minutes while visible (at most one fetch per 30 s), it fetches
 * /_nuxt/builds/latest.json and compares its id with the build the page was served
 * from. On a change it reloads at once, unless the visitor has text in a field (the
 * terminal input, a `message` answer): then it waits for the next of those moments
 * when the field is empty. Errors and non-200 answers are ignored. A sessionStorage
 * guard stops a second reload for the same build within 60 s.
 */

export const CHECK_EVERY_MS = 5 * 60 * 1000
export const MIN_GAP_MS = 30 * 1000
export const RELOAD_GUARD_MS = 60 * 1000
export const GUARD_KEY = 'build-check:reloaded'

export interface BuildCheckOptions {
  /** The build this page was served from: useRuntimeConfig().app.buildId. */
  buildId: string
  /** The latest.json URL, e.g. `${baseURL}${buildAssetsDir}builds/latest.json`. */
  latestUrl: string
  fetch?: typeof globalThis.fetch
  reload?: () => void
  now?: () => number
  win?: Window
}

const TEXT_INPUT = 'input:not([type]), input[type="text"], input[type="search"], input[type="email"], input[type="url"], input[type="tel"], textarea'

/** True when reloading would throw away something the visitor typed. */
export function hasTypedText (doc: Document): boolean {
  const active = doc.activeElement
  if (active instanceof HTMLElement && active.isContentEditable) return true
  return Array.from(doc.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(TEXT_INPUT))
    .some(field => field.value.length > 0)
}

const readGuard = (win: Window): { id?: string, at?: number } => {
  try {
    return JSON.parse(win.sessionStorage.getItem(GUARD_KEY) ?? '{}') ?? {}
  } catch {
    return {}
  }
}

const writeGuard = (win: Window, id: string, at: number) => {
  try {
    win.sessionStorage.setItem(GUARD_KEY, JSON.stringify({ id, at }))
  } catch {
    // Private windows and blocked storage: reload without the guard.
  }
}

/** Starts the check; returns a function that removes the listeners and the timer. */
export function startBuildCheck (options: BuildCheckOptions): () => void {
  const win = options.win ?? window
  const doc = win.document
  const doFetch = options.fetch ?? win.fetch.bind(win)
  const reload = options.reload ?? (() => win.location.reload())
  const now = options.now ?? Date.now

  let lastFetch = -Infinity
  let inFlight = false
  /** A newer build seen while the visitor was typing. */
  let pending: string | null = null

  const tryReload = (id: string) => {
    if (hasTypedText(doc)) {
      pending = id
      return
    }
    const guard = readGuard(win)
    if (guard.id === id && typeof guard.at === 'number' && now() - guard.at < RELOAD_GUARD_MS) return
    pending = null
    writeGuard(win, id, now())
    reload()
  }

  const check = async () => {
    if (doc.visibilityState !== 'visible') return
    if (pending) {
      tryReload(pending)
      return
    }
    if (inFlight || now() - lastFetch < MIN_GAP_MS) return
    inFlight = true
    lastFetch = now()
    try {
      const response = await doFetch(options.latestUrl, { cache: 'no-store' })
      if (response.status !== 200) return
      const latest: unknown = await response.json()
      const id = typeof latest === 'object' && latest !== null ? (latest as { id?: unknown }).id : undefined
      if (typeof id === 'string' && id.length > 0 && id !== options.buildId) tryReload(id)
    } catch {
      // Offline, mid-deploy, bad JSON: try again at the next moment.
    } finally {
      inFlight = false
    }
  }

  const onVisibility = () => {
    if (doc.visibilityState === 'visible') void check()
  }
  const onPageShow = (event: PageTransitionEvent) => {
    if (event.persisted) void check()
  }
  const onFocus = () => void check()

  doc.addEventListener('visibilitychange', onVisibility)
  win.addEventListener('pageshow', onPageShow)
  win.addEventListener('focus', onFocus)
  const timer = win.setInterval(() => void check(), CHECK_EVERY_MS)

  return () => {
    doc.removeEventListener('visibilitychange', onVisibility)
    win.removeEventListener('pageshow', onPageShow)
    win.removeEventListener('focus', onFocus)
    win.clearInterval(timer)
  }
}
