import { DISLIKE_NOTE } from '@/lib/useDislikedNames'

/** Beside a shopping-list line the user has marked as a dislike: the line stays, and says so. */
export function DislikeMark() {
  return (
    <span className="text-label text-signal-info" data-testid="dislike-mark">
      {' '}
      ({DISLIKE_NOTE})
    </span>
  )
}
