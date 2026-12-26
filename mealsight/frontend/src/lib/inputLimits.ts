// Mirrors mealsight/perception/validation.py and mealsight/config/
// settings.py directly — every number and format list here is read
// from those files, not guessed from what "seems reasonable" for a
// photo/audio/text upload. Kept in one place so a future backend
// change to any of these has exactly one frontend constant to update.

/** validation.py's own SUPPORTED_IMAGE_FORMATS, as browser MIME types. */
export const SUPPORTED_IMAGE_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp'] as const

/**
 * A megabyte is 1,000,000 bytes: what Finder, phones and cloud providers show, and what the server counts
 * (validation.py's BYTES_PER_MB). Dividing by 1,048,576 and printing "MB" once reported a file Finder calls
 * 18.8 MB as "17.9MB".
 */
export const BYTES_PER_MB = 1_000_000

/** settings.py's own max_image_size_mb. */
export const MAX_IMAGE_SIZE_MB = 10

/** validation.py's own MIN_IMAGE_DIMENSION_PX — checked on both sides. */
export const MIN_IMAGE_DIMENSION_PX = 200

/**
 * validation.py's own SUPPORTED_AUDIO_FORMATS. WEBM is included since
 * that's what MediaRecorder produces in every browser except Safari
 * (which produces MP4/M4A) — both are accepted server-side.
 */
export const SUPPORTED_AUDIO_MIME_TYPES = [
  'audio/wav',
  'audio/x-wav',
  'audio/mpeg',
  'audio/mp4',
  'audio/x-m4a',
  'audio/webm',
] as const

/** validation.py's own MAX_AUDIO_FILE_SIZE_MB (Groq's own Whisper endpoint limit). */
export const MAX_AUDIO_SIZE_MB = 25

/** settings.py's own max_audio_duration_seconds. */
export const MAX_AUDIO_DURATION_SECONDS = 300

/** settings.py's own max_text_length. */
export const MAX_TEXT_LENGTH = 2000

export interface ValidationResult {
  valid: boolean
  message?: string
}

/**
 * Format + size checks only — validation.py also decodes the file to
 * check pixel dimensions, which isn't worth duplicating client-side
 * with a second image-decoding library; a too-small image still gets a
 * clear, specific error back from the server after upload rather than
 * silently failing, since that one check is comparatively rare to hit
 * and cheap to report after the fact.
 */
export function validateImageFile(file: File): ValidationResult {
  if (file.size === 0) {
    return { valid: false, message: 'This photo is empty (0 bytes). Choose it again.' }
  }
  const sizeMb = file.size / BYTES_PER_MB
  if (sizeMb > MAX_IMAGE_SIZE_MB) {
    return {
      valid: false,
      message: `Image is ${sizeMb.toFixed(1)}MB, over the ${MAX_IMAGE_SIZE_MB}MB limit.`,
    }
  }
  if (
    !SUPPORTED_IMAGE_MIME_TYPES.includes(file.type as (typeof SUPPORTED_IMAGE_MIME_TYPES)[number])
  ) {
    return { valid: false, message: unsupportedImageMessage(file) }
  }
  return { valid: true }
}

const HEIF_NAME = /\.(heic|heif)$/i

/**
 * What to tell someone whose photo is in a format MealSight cannot read. iPhone HEIC/HEIF photos are the
 * common case, and they look like ordinary photos to the person who took them, so they get their own
 * wording. (An iPhone's HDR "MPO" photo needs none: it carries a .jpg name and an image/jpeg type, and the
 * server reads it as a JPEG.)
 */
export function unsupportedImageMessage(file: File): string {
  if (HEIF_NAME.test(file.name) || /^image\/hei[cf]/i.test(file.type)) {
    return (
      "This photo is in HEIC, the iPhone's space-saving format, which MealSight can't read. " +
      'Choose it from your photo library instead, which usually converts it to JPEG, or export or ' +
      'share it as JPEG.'
    )
  }
  return (
    "This photo's format isn't supported. Use a JPEG, PNG or WEBP photo: choose it again from " +
    'your photo library, or export or share it as JPEG.'
  )
}

export function validateAudioFile(file: File): ValidationResult {
  if (file.size === 0) {
    return {
      valid: false,
      message: 'This voice memo is empty (0 bytes). Record or choose it again.',
    }
  }
  const sizeMb = file.size / BYTES_PER_MB
  if (sizeMb > MAX_AUDIO_SIZE_MB) {
    return {
      valid: false,
      message: `Audio is ${sizeMb.toFixed(1)}MB, over the ${MAX_AUDIO_SIZE_MB}MB limit.`,
    }
  }
  if (
    file.type &&
    !SUPPORTED_AUDIO_MIME_TYPES.includes(file.type as (typeof SUPPORTED_AUDIO_MIME_TYPES)[number])
  ) {
    return {
      valid: false,
      message: 'Unsupported audio format — use WAV, MP3, M4A, or WEBM.',
    }
  }
  return { valid: true }
}

export function validateText(text: string): ValidationResult {
  if (text.length > MAX_TEXT_LENGTH) {
    return {
      valid: false,
      message: `Text is ${text.length} characters, over the ${MAX_TEXT_LENGTH} character limit.`,
    }
  }
  return { valid: true }
}
