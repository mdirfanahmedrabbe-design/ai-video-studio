import { useState, useEffect } from 'react'
import { api } from '../lib/api'

export default function Media() {
  const [data, setData] = useState<any>({})

  async function load() {
    try { setData(await api('/v1/media')) } catch (e: any) { setData({ error: e.message }) }
  }
  useEffect(() => { load() }, [])

  return (
    <div>
      <h2>Media / Assets</h2>
      <div className="card">
        <pre>{JSON.stringify(data, null, 2).slice(0, 4000)}</pre>
      </div>
    </div>
  )
}
