import { describe, expect, it } from 'vitest'

import { BYTES_PER_MB, validateAudioFile, validateImageFile } from '@/lib/inputLimits'

const file = (name: string, type: string): File => new File([new Uint8Array(1024)], name, { type })

describe('validateImageFile', () => {
  it('accepts an iPhone HDR (MPO) photo, which the browser reports as an ordinary .jpg', () => {
    expect(validateImageFile(file('IMG_0042.jpg', 'image/jpeg')).valid).toBe(true)
  })

  it('accepts PNG and WEBP', () => {
    expect(validateImageFile(file('a.png', 'image/png')).valid).toBe(true)
    expect(validateImageFile(file('a.webp', 'image/webp')).valid).toBe(true)
  })

  it('explains HEIC in terms of what to do, whether the type or only the name says so', () => {
    for (const f of [
      file('IMG_1.HEIC', 'image/heic'),
      file('IMG_1.heic', ''),
      file('x', 'image/heif'),
    ]) {
      const result = validateImageFile(f)
      expect(result.valid).toBe(false)
      expect(result.message).toContain('HEIC')
      expect(result.message).toContain('export or share it as JPEG')
    }
  })

  it('gives other unsupported formats wording that says what to do, not just what is wrong', () => {
    const result = validateImageFile(file('anim.gif', 'image/gif'))
    expect(result.valid).toBe(false)
    expect(result.message).toContain('JPEG, PNG or WEBP')
    expect(result.message).toContain('export or share it as JPEG')
    expect(result.message).not.toContain('Unsupported image format')
  })
})

const sized = (name: string, type: string, bytes: number): File => {
  const f = new File([], name, { type })
  Object.defineProperty(f, 'size', { value: bytes })
  return f
}

describe('file sizes are in megabytes as people read them', () => {
  it('a megabyte is a million bytes', () => {
    expect(BYTES_PER_MB).toBe(1_000_000)
  })

  it('reports what Finder shows: 18.8 MB, not 17.9', () => {
    const result = validateImageFile(sized('big.png', 'image/png', 18_800_000))
    expect(result.valid).toBe(false)
    expect(result.message).toBe('Image is 18.8MB, over the 10MB limit.')
  })

  it('is exactly ten million bytes for a photo and twenty-five million for a voice memo', () => {
    expect(validateImageFile(sized('a.png', 'image/png', 10_000_000)).valid).toBe(true)
    expect(validateImageFile(sized('a.png', 'image/png', 10_000_001)).valid).toBe(false)
    expect(validateAudioFile(sized('a.wav', 'audio/wav', 25_000_000)).valid).toBe(true)
    expect(validateAudioFile(sized('a.wav', 'audio/wav', 26_000_000)).message).toBe(
      'Audio is 26.0MB, over the 25MB limit.',
    )
  })
})

describe('an empty file says it is empty', () => {
  it('for a photo', () => {
    const result = validateImageFile(sized('empty.jpg', 'image/jpeg', 0))
    expect(result.valid).toBe(false)
    expect(result.message).toBe('This photo is empty (0 bytes). Choose it again.')
  })

  it('for a voice memo', () => {
    const result = validateAudioFile(sized('empty.wav', 'audio/wav', 0))
    expect(result.valid).toBe(false)
    expect(result.message).toContain('empty (0 bytes)')
  })
})
