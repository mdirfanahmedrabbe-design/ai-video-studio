export function getBackendUrl(): string {
  try { return (localStorage.getItem('backend_url') || '').trim().replace(/\/$/, '') } catch { return '' }
}
export function setBackendUrl(url: string) {
  try { localStorage.setItem('backend_url', (url || '').trim().replace(/\/$/, '')) } catch {}
}
export function isBrowserMode(): boolean { return !getBackendUrl() }