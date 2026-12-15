import { isObject, readJson, writeJson } from '@/lib/persist'

const SCROLL_KEY = 'mealsight.scroll.v1'

const check = (v: unknown): Record<string, number> | null => {
  if (!isObject(v)) return null
  return Object.fromEntries(
    Object.entries(v).filter(([, y]) => typeof y === 'number' && y >= 0),
  ) as Record<string, number>
}

/** Where each page was scrolled to when it was left (this tab only: a position is meaningless after a restart). */
export function savedScroll(path: string): number {
  return readJson(SCROLL_KEY, 'session', check)?.[path] ?? 0
}

export function rememberScroll(path: string, y: number): void {
  const all = readJson(SCROLL_KEY, 'session', check) ?? {}
  writeJson(SCROLL_KEY, { ...all, [path]: Math.max(0, Math.round(y)) }, 'session')
}
