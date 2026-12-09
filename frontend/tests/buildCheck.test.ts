import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CHECK_EVERY_MS, GUARD_KEY, MIN_GAP_MS, RELOAD_GUARD_MS, startBuildCheck } from '~/utils/buildCheck'

const LATEST = '/_nuxt/builds/latest.json'

const answer = (status: number, body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } }))

let visibility: DocumentVisibilityState = 'visible'
let stop: () => void = () => {}

const setVisible = (state: DocumentVisibilityState) => {
  visibility = state
  document.dispatchEvent(new Event('visibilitychange'))
}

/** Let the fetch and response.json() promises settle. */
const settle = async () => {
  for (let i = 0; i < 5; i++) await Promise.resolve()
  await vi.advanceTimersByTimeAsync(0)
}

const start = (fetch: ReturnType<typeof vi.fn>, reload = vi.fn()) => {
  stop = startBuildCheck({ buildId: 'old', latestUrl: LATEST, fetch: fetch as unknown as typeof globalThis.fetch, reload, now: Date.now })
  return reload
}

beforeEach(() => {
  vi.useFakeTimers()
  visibility = 'visible'
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility })
  sessionStorage.clear()
  document.body.innerHTML = '<input id="terminal-command" type="text">'
})

afterEach(() => {
  stop()
  vi.useRealTimers()
  document.body.innerHTML = ''
})

describe('open-tab build check', () => {
  it('reloads when the tab becomes visible on a new build, fetching with no-store', async () => {
    const fetch = vi.fn(() => answer(200, { id: 'new', timestamp: 1 }))
    const reload = start(fetch)
    setVisible('hidden')
    setVisible('visible')
    await settle()
    expect(fetch).toHaveBeenCalledWith(LATEST, { cache: 'no-store' })
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('does nothing while the build is the same, on errors or on non-200', async () => {
    const fetch = vi.fn()
      .mockImplementationOnce(() => answer(200, { id: 'old' }))
      .mockImplementationOnce(() => Promise.reject(new TypeError('offline')))
      .mockImplementationOnce(() => answer(404, { id: 'new' }))
      .mockImplementationOnce(() => Promise.resolve(new Response('not json', { status: 200 })))
    const reload = start(fetch)
    for (let i = 0; i < 4; i++) {
      window.dispatchEvent(new Event('focus'))
      await settle()
      await vi.advanceTimersByTimeAsync(MIN_GAP_MS)
    }
    expect(fetch).toHaveBeenCalledTimes(4)
    expect(reload).not.toHaveBeenCalled()
  })

  it('fetches at most once per 30 s, polls every 5 minutes while visible, never while hidden', async () => {
    const fetch = vi.fn(() => answer(200, { id: 'old' }))
    start(fetch)
    window.dispatchEvent(new Event('focus'))
    await settle()
    window.dispatchEvent(new Event('focus'))
    setVisible('visible')
    await settle()
    expect(fetch).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(CHECK_EVERY_MS)
    expect(fetch).toHaveBeenCalledTimes(2)

    setVisible('hidden')
    await vi.advanceTimersByTimeAsync(CHECK_EVERY_MS)
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('checks when the page comes back from the back/forward cache', async () => {
    const fetch = vi.fn(() => answer(200, { id: 'new' }))
    const reload = start(fetch)
    window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: false }))
    await settle()
    expect(fetch).not.toHaveBeenCalled()
    window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }))
    await settle()
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('waits while the terminal input has text and reloads at the next visible moment once it is empty', async () => {
    const fetch = vi.fn(() => answer(200, { id: 'new' }))
    const reload = start(fetch)
    const input = document.querySelector('input') as HTMLInputElement
    input.value = 'resu'
    window.dispatchEvent(new Event('focus'))
    await settle()
    expect(reload).not.toHaveBeenCalled()

    setVisible('hidden')
    setVisible('visible')
    await settle()
    expect(reload).not.toHaveBeenCalled()

    input.value = ''
    setVisible('hidden')
    setVisible('visible')
    await settle()
    expect(reload).toHaveBeenCalledTimes(1)
    // The pending reload needed no second fetch.
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('does not reload twice for the same build within 60 s', async () => {
    const fetch = vi.fn(() => answer(200, { id: 'new' }))
    sessionStorage.setItem(GUARD_KEY, JSON.stringify({ id: 'new', at: Date.now() }))
    const reload = start(fetch)
    window.dispatchEvent(new Event('focus'))
    await settle()
    expect(reload).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(RELOAD_GUARD_MS)
    window.dispatchEvent(new Event('focus'))
    await settle()
    expect(reload).toHaveBeenCalledTimes(1)
    expect(JSON.parse(sessionStorage.getItem(GUARD_KEY) ?? '{}').id).toBe('new')
  })
})
