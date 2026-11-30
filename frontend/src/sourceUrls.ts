export function splitSourceUrls(value: string): string[] {
  const text = value || ''
  const starts = Array.from(text.matchAll(/https?:\/\//gi)).filter(match => !match.index || !/[?=&]/.test(text.charAt(match.index - 1))).map(match => match.index!)
  const result: string[] = []
  for (let i = 0; i < starts.length; i++) {
    let candidate = text.slice(starts[i], starts[i + 1] ?? text.length).split(/[\s；<>"']/)[0].replace(/[;，,。]+$/, '')
    const semicolon = candidate.indexOf(';'), question = candidate.indexOf('?')
    if (semicolon >= 0 && (question < 0 || question > semicolon)) candidate = candidate.slice(0, semicolon)
    try {
      const url = new URL(candidate)
      if ((url.protocol === 'http:' || url.protocol === 'https:') && url.hostname && !url.username && !url.password && !result.includes(candidate)) result.push(candidate)
    } catch { /* Ignore text that is not a URL. */ }
  }
  return result
}

export function validSourceUrlInput(value: string): boolean {
  const urls = splitSourceUrls(value)
  let remainder = value
  for (const url of [...urls].sort((a, b) => b.length - a.length)) remainder = remainder.split(url).join('')
  return !value.trim() || (urls.length > 0 && !remainder.replace(/[\s;；,，。]/g, ''))
}
