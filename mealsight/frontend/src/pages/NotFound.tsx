import { Link, useLocation } from 'react-router-dom'

/** Any address the app has no page for: said plainly, inside the navigation, with a way back. */
export function NotFound() {
  const { pathname } = useLocation()
  return (
    <section className="rounded-sm bg-paper-raised p-8" data-testid="not-found">
      <h1 className="text-title text-ink-900">Page not found</h1>
      <p className="mt-4 text-body-lg text-ink-900">
        There is no page at <span className="font-mono">{pathname}</span>. It may have moved, or the
        address may be mistyped.
      </p>
      <Link
        to="/"
        className="mt-6 inline-block rounded-sm border border-ink-900 px-4 py-2 text-body-lg font-medium text-ink-900 hover:bg-paper-1"
      >
        Back to the home page
      </Link>
    </section>
  )
}
