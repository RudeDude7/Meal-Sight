/**
 * Folds accented Latin letters to the plain letters a keyboard can type ("jalapeño" -> "jalapeno", "Crème
 * fraîche" -> "Creme fraiche"), so a search box finds a name whether or not the accent was typed. The same fold the
 * match key applies (mealsight.matching.normalize.fold_accents); the few letters that do not decompose are
 * listed here as there, and backend/tests/test_matching/test_accent_map_frontend.py fails if the two lists differ.
 */
export const ACCENT_LETTER_MAP: Record<string, string> = {
  ß: 'ss',
  æ: 'ae',
  œ: 'oe',
  ø: 'o',
  ł: 'l',
  đ: 'd',
  ð: 'd',
  þ: 'th',
  ı: 'i',
  Æ: 'AE',
  Œ: 'OE',
  Ø: 'O',
  Ł: 'L',
  Đ: 'D',
  Ð: 'D',
  Þ: 'Th',
}

export function foldAccents(text: string): string {
  const mapped = [...text].map((ch) => ACCENT_LETTER_MAP[ch] ?? ch).join('')
  return mapped.normalize('NFKD').replace(/\p{M}/gu, '')
}

/** The form a search compares in: accents folded, then lowercased (so capital accented letters fold too). */
export function foldForSearch(text: string): string {
  return foldAccents(text).toLowerCase()
}
