import { useState, useEffect } from 'react'
import { api } from '../lib/api'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া মিডিয়া তালিকা লোড করা যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Media() {
  const [data, setData] = useState<any>({})

  async function load() {
    try { setData(await api('/v1/media')) }
    catch (e: any) { setData({ error: (e as any)?.message || BACKEND_NOTE }) }
  }
  useEffect(() => { load() }, [])

  return (
    <div>
      <h2>Media / Assets</h2>
      {data?.error && <div className="card" style={{ color: '#f88' }}>{data.error}</div>}
      <div className="card">
        <pre>{JSON.stringify(data, null, 2).slice(0, 4000)}</pre>
      </div>
      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}