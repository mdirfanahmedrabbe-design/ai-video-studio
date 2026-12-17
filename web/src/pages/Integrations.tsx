import { useState, useEffect } from 'react'
import { api } from '../lib/api'

export default function Integrations() {
  const [data, setData] = useState<any>({ connectors: [] })

  async function load() { setData(await api('/v1/integrations')) }
  useEffect(() => { load() }, [])

  async function connect(id: string) {
    try {
      const r = await api(`/v1/integrations/${id}/connect`, { method: 'POST' })
      alert(r.connect_url || 'needs credentials')
    } catch (e: any) { alert(e.message) }
  }

  return (
    <div>
      <h2>Integrations</h2>
      <div className="card">Honest status: connectors need your account/keys; no fake connections.</div>
      {(data.connectors || []).map((c: any) => (
        <div className="card" key={c.id}>
          <div>{c.name || c.id} · {c.status}</div>
          <button onClick={() => connect(c.id)}>Connect</button>
        </div>
      ))}
    </div>
  )
}
