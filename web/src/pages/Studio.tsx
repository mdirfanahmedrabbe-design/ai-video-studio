import { useState } from 'react'
import { api } from '../lib/api'

const STEPS = ['research','fact_check','script','scene_plan','media','voice','overlays','edit','quality_check','render']
const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া রেন্ডার, TTS, কী সংরক্ষণ ও জব চালানো যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Studio() {
  const [topic, setTopic] = useState('সমুদ্রের গভীরতা')
  const [minutes, setMinutes] = useState(1)
  const [aspect, setAspect] = useState('16:9')
  const [projectId, setProjectId] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<any>(null)
  const [msg, setMsg] = useState('')
  const [reply, setReply] = useState('')

  async function createAndRun() {
    setMsg('')
    try {
      const p = await api('/v1/projects', { method: 'POST', body: JSON.stringify({ topic, length_minutes: minutes, aspect_ratio: aspect, language: 'bn' }) })
      setProjectId(p.id)
      const j = await api(`/v1/projects/${p.id}/jobs`, { method: 'POST', body: JSON.stringify({ action: 'run' }) })
      setJobId(j.id)
      poll(j.id)
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function poll(id: string) {
    const tick = async () => {
      try {
        const j = await api(`/v1/jobs/${id}`)
        setJob(j)
        if (j.state === 'RUNNING' || j.state === 'PENDING') setTimeout(tick, 2000)
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    }
    tick()
  }

  async function resume() {
    if (!jobId) return
    try { await api(`/v1/jobs/${jobId}/resume`, { method: 'POST' }); poll(jobId) }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function sendEdit() {
    if (!projectId || !msg) return
    try {
      const r = await api(`/v1/projects/${projectId}/chat`, { method: 'POST', body: JSON.stringify({ message: msg }) })
      setReply(r.reply || '')
      setMsg('')
    } catch (e: any) { setReply(e.message || BACKEND_NOTE) }
  }

  return (
    <div>
      <h2>Studio</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card">
        <input value={topic} onChange={e => setTopic(e.target.value)} placeholder="Topic" />
        <div className="row">
          <input type="number" value={minutes} onChange={e => setMinutes(Number(e.target.value))} />
          <select value={aspect} onChange={e => setAspect(e.target.value)}>
            <option>16:9</option><option>9:16</option>
          </select>
          <button onClick={createAndRun}>Create & Run</button>
        </div>
      </div>
      {job && (
        <div className="card">
          <div>State: {job.state}</div>
          {STEPS.map(s => (
            <div key={s}>{s}: {job.steps?.[s]?.status || 'pending'} {job.steps?.[s]?.summary}</div>
          ))}
          {job.state !== 'COMPLETED' && job.state !== 'RUNNING' && <button onClick={resume}>Resume</button>}
        </div>
      )}
      {projectId && (
        <div className="card">
          <textarea value={msg} onChange={e => setMsg(e.target.value)} placeholder="Chat edit command" />
          <button onClick={sendEdit}>Send</button>
          <div>{reply}</div>
        </div>
      )}
      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}