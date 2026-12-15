import { useEffect, useLayoutEffect } from 'react'
import { useLocation } from 'react-router-dom'

import { rememberScroll, savedScroll } from '@/lib/scrollMemory'

const RESTORE_FOR_MS = 3000
const RESTORE_EVERY_MS = 100

/**
 * Puts each page back where the user left it. The position is saved as the page is left (a layout effect's
 * cleanup runs before the next page replaces the content, so the height is still the old page's) and as the tab is
 * hidden or reloaded. A page fills in after its data arrives, so on return the restore keeps trying until the page is
 * tall enough to scroll that far, or gives up after a few seconds and stays at the top. A page with nothing saved
 * starts at the top.
 */
export function ScrollMemory() {
  const { pathname } = useLocation()

  useLayoutEffect(() => {
    const save = (): void => rememberScroll(pathname, window.scrollY)
    window.addEventListener('pagehide', save)
    return () => {
      save()
      window.removeEventListener('pagehide', save)
    }
  }, [pathname])

  useEffect(() => {
    const target = savedScroll(pathname)
    if (target <= 0) {
      window.scrollTo(0, 0)
      return
    }
    const started = Date.now()
    const timer = setInterval(() => {
      const reachable = document.documentElement.scrollHeight - window.innerHeight
      if (reachable >= target || Date.now() - started > RESTORE_FOR_MS) {
        window.scrollTo(0, Math.min(target, Math.max(reachable, 0)))
        clearInterval(timer)
      }
    }, RESTORE_EVERY_MS)
    return () => clearInterval(timer)
  }, [pathname])

  return null
}
