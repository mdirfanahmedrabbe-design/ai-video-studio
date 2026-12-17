import { useState, useEffect } from 'react'
import { api } from '../lib/api'

const AGENTS = ['research','script','scene','visual','quality','orchestrator']
const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া কী সংরক্ষণ, পরীক্ষা ও মডেল নির্ধারণ করা যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Keys() {
  const [data, setData] = useState<any>({ keys: [], paid_consent: false, agent_models: {} })
  const [raw, setRaw] = useState('')
  const [label, setLabel] = useState('')
  const [tier, setTier] = useState('free')
  const [consent, setConsent] = useState(false)
  const [msg, setMsg] = useState('')

  async function load() {
    try {
      const d = await api('/v1/keys')
      setData(d); setConsent(d.paid_consent); setMsg('')
    } catch (e: any) {
      setData({ keys: [], paid_consent: false, agent_models: {}, error: e.message || BACKEND_NOTE })
    }
  }
  useEffect(() => { load() }, [])

  async function add() {
    try { await api('/v1/keys', { method: 'POST', body: JSON.stringify({ api_key: raw, label, tier }) }); setRaw(''); load() }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  async function test(id: string) { try { await api(`/v1/keys/${id}/test`, { method: 'POST' }); load() } catch (e: any) { setMsg(e.message || BACKEND_NOTE) } }
  async function del(id: string) { try { await api(`/v1/keys/${id}`, { method: 'DELETE' }); load() } catch (e: any) { setMsg(e.message || BACKEND_NOTE) } }
  async function setConsentToggle(v: boolean) {
    try { await api('/v1/keys/consent', { method: 'PUT', body: JSON.stringify({ enabled: v }) }); setConsent(v) }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  async function setAgentModel(agent: string, model: string) {
    try { await api(`/v1/keys/agents/${agent}`, { method: 'PUT', body: JSON.stringify({ model }) }); load() }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  return (
    <div>
      <h2>Gemini Keys</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      {data.error && <div className="card" style={{ color: '#f88' }}>{data.error}</div>}
      <div className="card">
        <input value={raw} onChange={e => setRaw(e.target.value)} placeholder="API key (server-side only)" />
        <input value={label} onChange={e => setLabel(e.target.value)} placeholder="Label" />
        <select value={tier} onChange={e => setTier(e.target.value)}><option value="free">free</option><option value="paid">paid</option></select>
        <button onClick={add}>Add Key</button>
      </div>
      <div className="card">
        <label><input type="checkbox" checked={consent} onChange={e => setConsentToggle(e.target.checked)} /> Paid consent</label>
      </div>
      <div className="card">
        <h3>Per-agent model</h3>
        {AGENTS.map(a => (
          <div key={a} className="row">
            <div className="col">{a}</div>
            <input defaultValue={data.agent_models?.[a]?.model || ''} onBlur={e => setAgentModel(a, e.target.value)} />
          </div>
        ))}
      </div>
      {(data.keys || []).map((k: any) => (
        <div className="card" key={k.id}>
          <div>{k.label} · {k.status} · {k.masked_key}</div>
          <div>models: {(k.models || []).join(', ')}</div>
          <div>usage: {JSON.stringify(k.usage)}</div>
          {k.cooldown_until && <div>cooldown until {k.cooldown_until}</div>}
          <button onClick={() => test(k.id)}>Test</button>
          <button onClick={() => del(k.id)}>Delete</button>
        </div>
      ))}
      <div className="card">
        <h3>Free fallback pool</h3>
        <pre>{JSON.stringify(data.free_pool, null, 2)}</pre>
      </div>
      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}