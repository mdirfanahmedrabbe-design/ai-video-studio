import { useState, useEffect } from 'react'
import { api } from '../lib/api'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া স্কিল তালিকা, চালানো ও ইম্পোর্ট করা যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Skills() {
  const [list, setList] = useState<any[]>([])
  const [q, setQ] = useState('')
  const [manifest, setManifest] = useState('')
  const [msg, setMsg] = useState('')

  async function load() {
    try {
      const d = await api('/v1/skills' + (q ? `?q=${encodeURIComponent(q)}` : ''))
      setList(d.skills || d.items || d || [])
      setMsg('')
    } catch (e: any) {
      setList([])
      setMsg(e.message || BACKEND_NOTE)
    }
  }
  useEffect(() => { load() }, [q])

  async function toggle(id: string, enabled: boolean) {
    try { await api(`/v1/skills/${id}/toggle`, { method: 'POST', body: JSON.stringify({ enabled }) }); load() }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  async function run(id: string) {
    try { const r = await api(`/v1/skills/${id}/run`, { method: 'POST', body: JSON.stringify({ inputs: {} }) }); setMsg(JSON.stringify(r)) }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  async function addCustom() {
    try {
      await api('/v1/skills/custom', { method: 'POST', body: JSON.stringify({ manifest: JSON.parse(manifest), enabled: true }) })
      setMsg('added'); load()
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  return (
    <div>
      <h2>Skills</h2>
      <input value={q} onChange={e => setQ(e.target.value)} placeholder="search" />
      <div className="card">
        <h3>Custom Skill Center</h3>
        <textarea value={manifest} onChange={e => setManifest(e.target.value)} placeholder="JSON manifest" />
        <button onClick={addCustom}>Import Manifest</button>
        <div>{msg}</div>
      </div>
      {list.map((s: any) => (
        <div className="card" key={s.id}>
          <div>{typeof s.name === 'object' ? (s.name.bn || s.name.en) : s.name} ({s.id}) · {s.category} · {s.enabled ? 'enabled' : 'disabled'}</div>
          <button onClick={() => toggle(s.id, !s.enabled)}>{s.enabled ? 'Disable' : 'Enable'}</button>
          <button onClick={() => run(s.id)}>Test</button>
        </div>
      ))}
      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}