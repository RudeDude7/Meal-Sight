import { describe, expect, it } from 'vitest'

import { validateImageFile } from '@/lib/inputLimits'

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
