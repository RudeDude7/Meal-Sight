import { apiRequest, apiRequestMultipart } from '@/api/client'
import { clientTimezone } from '@/lib/timezone'
import type { RecommendationAccepted, RecommendationSessionResponse } from '@/types/recommendation'

export interface RecommendInput {
  image?: File
  audio?: File
  text?: string
  /** JSON for the `profile` form field (lib/browserProfile.profileToRequestField); omitted when null. */
  profile?: string | null
}

/** POST /api/recommend — multipart upload, returns 202 immediately with a session to poll or stream. */
export async function postRecommend(
  input: RecommendInput,
  signal?: AbortSignal,
): Promise<RecommendationAccepted> {
  const formData = new FormData()
  if (input.image) formData.set('image', input.image)
  if (input.audio) formData.set('audio', input.audio)
  if (input.text) formData.set('text', input.text)
  if (input.profile) formData.set('profile', input.profile)
  // So "expiring soon" in the run counts days on the calendar the Pantry page shows.
  formData.set('timezone', clientTimezone())
  return apiRequestMultipart<RecommendationAccepted>('/api/recommend', formData, signal)
}

/** GET /api/recommend/{session_id} — poll for a session's current status/result. */
export async function getRecommendationSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<RecommendationSessionResponse> {
  return apiRequest<RecommendationSessionResponse>(
    `/api/recommend/${encodeURIComponent(sessionId)}`,
    {
      signal,
    },
  )
}
