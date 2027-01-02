/** Where the full statement lives (the repository's document; the app has no page for it). */
export const PRIVACY_DOC_URL =
  'https://github.com/RudeDude7/Meal-Sight/blob/main/mealsight/docs/SECURITY_AND_PRIVACY.md'

/**
 * Said BEFORE the visitor chooses a photo or records their voice, not after: a photo goes to Mistral and
 * audio goes to Groq to be analysed, and the demo has one shared pantry and no accounts. The wording is the
 * short form of docs/SECURITY_AND_PRIVACY.md, which it links to.
 */
export function UploadPrivacyNote({ photoOnly = false }: { photoOnly?: boolean }) {
  return (
    <p className="text-label text-ink-600" data-testid="upload-privacy-note">
      <strong className="font-medium text-ink-900">Before you upload:</strong>{' '}
      {photoOnly
        ? 'photos go to Mistral for analysis.'
        : 'photos go to Mistral and voice to Groq for analysis.'}{' '}
      This demo is shared and not private, so use food you don’t mind others seeing.{' '}
      <a
        href={PRIVACY_DOC_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="underline hover:text-ink-900"
      >
        What happens to your data
      </a>
      .
    </p>
  )
}
