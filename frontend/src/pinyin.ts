/** tiao2 → tiáo，用于显示拼音 */
const TONES: Record<string, string[]> = {
  a: ['ā', 'á', 'ǎ', 'à'],
  o: ['ō', 'ó', 'ǒ', 'ò'],
  e: ['ē', 'é', 'ě', 'è'],
  i: ['ī', 'í', 'ǐ', 'ì'],
  u: ['ū', 'ú', 'ǔ', 'ù'],
  ü: ['ǖ', 'ǘ', 'ǚ', 'ǜ'],
}

export function toneMark(syllable: string): string {
  const m = /^([a-zü:v]+)([1-5])$/i.exec(syllable.trim())
  if (!m) return syllable
  const base = m[1].toLowerCase().replace('u:', 'ü').replace('v', 'ü')
  const tone = Number(m[2])
  if (tone === 5) return base
  let i = base.search(/[ae]/)
  if (i < 0) i = base.indexOf('ou')
  if (i < 0) {
    for (let k = base.length - 1; k >= 0; k--) {
      if ('iouü'.includes(base[k])) {
        i = k
        break
      }
    }
  }
  if (i < 0) return base
  return base.slice(0, i) + TONES[base[i]][tone - 1] + base.slice(i + 1)
}

export const pinyinMarks = (p: string) => p.split(/\s+/).map(toneMark).join(' ')
