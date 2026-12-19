/** A short browser + OS label from a User-Agent string, e.g. "Safari on macOS". */
export function describeUserAgent(ua: string | null | undefined): string {
  if (!ua) return 'Unknown browser';
  if (/Firefox/i.test(ua)) {
    if (/Android/i.test(ua)) return 'Firefox on Android';
    if (/Mac/i.test(ua)) return 'Firefox on macOS';
    if (/Windows/i.test(ua)) return 'Firefox on Windows';
    if (/Linux/i.test(ua)) return 'Firefox on Linux';
    return 'Firefox';
  }
  if (/Chrome/i.test(ua) && !/Edg/i.test(ua)) {
    if (/Android/i.test(ua)) return 'Chrome on Android';
    if (/CrOS/i.test(ua)) return 'Chrome on ChromeOS';
    if (/Mac/i.test(ua)) return 'Chrome on macOS';
    if (/Windows/i.test(ua)) return 'Chrome on Windows';
    if (/Linux/i.test(ua)) return 'Chrome on Linux';
    return 'Chrome';
  }
  if (/Edg/i.test(ua)) return 'Edge';
  if (/Safari/i.test(ua)) {
    if (/iPhone|iPad/i.test(ua)) return 'Safari on iOS';
    return 'Safari on macOS';
  }
  if (/curl|python|httpx|wget/i.test(ua)) return 'Script';
  return 'Browser';
}
