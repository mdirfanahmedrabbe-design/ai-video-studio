import { useState, useEffect } from 'react'
import { api } from '../lib/api'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া ইন্টিগ্রেশন তালিকা লোড করা যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Integrations() {
  const [data, setData] = useState<any>({ connectors: [] })

  async function load() { try { setData(await api('/v1/integrations')) } catch (e: any) { setData({ connectors: [], error: e.message || BACKEND_NOTE }) } }
  useEffect(() => { load() }, [])

  async function connect(id: string) {
    try {
      const r = await api(`/v1/integrations/${id}/connect`, { method: 'POST' })
      alert(r.connect_url || 'needs credentials')
    } catch (e: any) { alert(e.message || BACKEND_NOTE) }
  }

  return (
    <div>
      <h2>Integrations</h2>
      {data.error && <div className="card" style={{ color: '#f88' }}>{data.error}</div>}
      <div className="card">Honest status: connectors need your account/keys; no fake connections.</div>
      {(data.connectors || []).map((c: any) => (
        <div className="card" key={c.id}>
          <div>{c.name || c.id} · {c.status}</div>
          <button onClick={() => connect(c.id)}>Connect</button>
        </div>
      ))}
      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}