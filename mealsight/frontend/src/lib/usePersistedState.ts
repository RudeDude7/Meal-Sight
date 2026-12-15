import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'

import { readJson, removeKey, writeJson, type StorageArea } from '@/lib/persist'

/**
 * useState that keeps its value in browser storage, for state the user would be annoyed to lose when they leave a page
 * and come back (a half-filled form, a chosen tab). The stored value is checked by `check` before it is used, so
 * something old or damaged falls back to `initial` instead of breaking the page. A value equal to `initial` is not
 * kept at all (there is nothing to restore). With storage blocked it is plain useState.
 */
export function usePersistedState<T>(
  key: string,
  area: StorageArea,
  initial: T,
  check: (value: unknown) => T | null,
): [T, Dispatch<SetStateAction<T>>] {
  const [value, setValue] = useState<T>(() => readJson(key, area, check) ?? initial)
  useEffect(() => {
    if (JSON.stringify(value) === JSON.stringify(initial)) removeKey(key, area)
    else writeJson(key, value, area)
    // `initial` is a constant default; only a change to the value should write.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, key, area])
  return [value, setValue]
}
