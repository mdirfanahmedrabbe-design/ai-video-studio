export function loadJSON<T>(key: string, fallback: T): T {
  try { const v = localStorage.getItem(key); return v ? JSON.parse(v) as T : fallback } catch { return fallback }
}
export function saveJSON(key: string, val: any) { try { localStorage.setItem(key, JSON.stringify(val)) } catch {} }
export function uid(prefix = 'id') { return prefix + '_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36) }