import { loadJSON, saveJSON, uid } from './storage'

const KEYS_KEY = 'bs_keys'
const CONSENT_KEY = 'bs_paid_consent'
const AGENTS_KEY = 'bs_agent_models'

export interface KeyRec { id: string; api_key: string; label: string; tier: string; status: string; models: string[]; last_error?: string; masked_key: string }

export function listKeys(): KeyRec[] { return loadJSON<KeyRec[]>(KEYS_KEY, []) }
export function saveKeys(k: KeyRec[]) { saveJSON(KEYS_KEY, k) }
export function addKey(api_key: string, label: string, tier: string): KeyRec {
  const rec: KeyRec = { id: uid('key'), api_key, label: label || 'Gemini Key', tier, status: 'UNKNOWN', models: [], masked_key: api_key.slice(0, 6) + '…' + api_key.slice(-4) }
  const ks = listKeys(); ks.unshift(rec); saveKeys(ks); return rec
}
export function deleteKey(id: string) { saveKeys(listKeys().filter(k => k.id !== id)) }
export function getConsent(): boolean { return loadJSON<boolean>(CONSENT_KEY, false) }
export function setConsent(v: boolean) { saveJSON(CONSENT_KEY, v) }
export function getAgentModels(): any { return loadJSON<any>(AGENTS_KEY, {}) }
export function setAgentModel(agent: string, model: string, key_id: string | null) {
  const m = getAgentModels(); m[agent] = { model, key_id }; saveJSON(AGENTS_KEY, m)
}

export async function testKey(id: string): Promise<{ status: string; detail: string; models: string[] }> {
  const k = listKeys().find(x => x.id === id)
  if (!k) return { status: 'ERROR', detail: 'Key not found', models: [] }
  try {
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models?key=${encodeURIComponent(k.api_key)}`)
    if (!r.ok) { const t = await r.text(); k.status = 'ERROR'; k.last_error = t.slice(0, 120); saveKeys(listKeys().map(x => x.id === id ? k : x)); return { status: 'ERROR', detail: t.slice(0, 120), models: [] } }
    const d = await r.json()
    const models = (d.models || []).map((m: any) => (m.name || '').replace('models/', '')).slice(0, 20)
    k.status = 'ACTIVE'; k.models = models; k.last_error = ''; saveKeys(listKeys().map(x => x.id === id ? k : x))
    return { status: 'ACTIVE', detail: 'OK', models }
  } catch (e: any) {
    k.status = 'ERROR'; k.last_error = e.message; saveKeys(listKeys().map(x => x.id === id ? k : x))
    return { status: 'ERROR', detail: e.message, models: [] }
  }
}

export async function callGemini(prompt: string, key: string, model = 'gemini-2.0-flash'): Promise<string> {
  const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(key)}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }] })
  })
  if (!r.ok) throw new Error('Gemini error: ' + r.status)
  const d = await r.json()
  return d?.candidates?.[0]?.content?.parts?.[0]?.text || ''
}