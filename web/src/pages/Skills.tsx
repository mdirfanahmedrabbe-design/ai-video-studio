import { useState, useEffect } from 'react'
import { api } from '../lib/api'

export default function Skills() {
  const [list, setList] = useState<any[]>([])
  const [q, setQ] = useState('')
  const [manifest, setManifest] = useState('')
  const [msg, setMsg] = useState('')

  async function load() {
    const d = await api('/v1/skills' + (q ? `?q=${encodeURIComponent(q)}` : ''))
    setList(d.skills || d.items || d || [])
  }
  useEffect(() => { load() }, [q])

  async function toggle(id: string, enabled: boolean) {
    await api(`/v1/skills/${id}/toggle`, { method: 'POST', body: JSON.stringify({ enabled }) }); load()
  }
  async function run(id: string) {
    const r = await api(`/v1/skills/${id}/run`, { method: 'POST', body: JSON.stringify({ inputs: {} }) })
    setMsg(JSON.stringify(r))
  }
  async function addCustom() {
    try {
      await api('/v1/skills/custom', { method: 'POST', body: JSON.stringify({ manifest: JSON.parse(manifest), enabled: true }) })
      setMsg('added'); load()
    } catch (e: any) { setMsg(e.message) }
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
    </div>
  )
}
