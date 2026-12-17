import { useState } from 'react'
import { api } from '../lib/api'
import { isBrowserMode } from '../lib/mode'
import { createProject, createJob, runJob, resumeJob, getProject, applyChatEdit, renderProjectVideo, updateProject } from '../lib/browserStudio'
import { generateScenesAI } from '../lib/sceneGen'
import { listKeys, getConsent } from '../lib/browserKeys'


const STEPS = ['research','fact_check','script','scene_plan','media','voice','overlays','edit','quality_check','render']
const BN_STEPS: Record<string,string> = {research:'গবেষণা',fact_check:'তথ্য যাচাই',script:'স্ক্রিপ্ট',scene_plan:'দৃশ্য পরিকল্পনা',media:'মিডিয়া',voice:'ভয়েস',overlays:'ওভারলে',edit:'সম্পাদনা',quality_check:'গুণমান যাচাই',render:'রেন্ডার'}
const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া রেন্ডার, TTS, কী সংরক্ষণ ও জব চালানো যাবে না; পাতার বিষয়বস্তু এখানে দেখতে পারেন।'

export default function Studio() {
  const browser = isBrowserMode()
  const [topic, setTopic] = useState('সমুদ্রের গভীরতা')
  const [minutes, setMinutes] = useState(1)
  const [aspect, setAspect] = useState('16:9')
  const [instructions, setInstructions] = useState('')
  const [projectId, setProjectId] = useState<string | null>(null)
  const [project, setProject] = useState<any>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<any>(null)
  const [msg, setMsg] = useState('')
  const [reply, setReply] = useState('')
  const [chatMsg, setChatMsg] = useState('')
  const [scenes, setScenes] = useState<any[]>([])
  const [renderUrl, setRenderUrl] = useState<string | null>(null)
  const [renderNote, setRenderNote] = useState<string>('')
  const [rendering, setRendering] = useState(false)

  async function createAndRun() {
    setMsg('')
    if (browser) {
      try {
        const p = createProject({ topic, length_minutes: minutes, aspect_ratio: aspect, language: 'bn', prompt: instructions })
        setProjectId(p.id); setProject(p); setScenes(p.scenes)
        // Try AI scene generation (free pool or Gemini with paid consent)
        try {
          const consent = getConsent()
          const keys = listKeys()
          const gk = consent && keys.length ? keys[0].api_key : null
          const aiScenes = await generateScenesAI(topic, minutes, aspect, instructions, gk, consent)
          p.scenes = aiScenes
          updateProject(p)
          setProject({ ...p }); setScenes([...aiScenes])
          setMsg('AI দৃশ্য তৈরি হয়েছে।')
        } catch (e: any) {
          setMsg('AI মডেল এখন কাজ করেনি; টেমপ্লেট দৃশ্য ব্যবহার করা হয়েছে। ' + (e?.message || ''))
        }
        const j = createJob(p.id); setJobId(j.id)
        await runJob(j.id, (jj) => setJob({ ...jj }))
      } catch (e: any) { setMsg(e.message || 'ত্রুটি') }
      return
    }
    try {
      const p = await api('/v1/projects', { method: 'POST', body: JSON.stringify({ topic, length_minutes: minutes, aspect_ratio: aspect, language: 'bn', prompt: instructions }) })
      setProjectId(p.id); setProject(p); setScenes(p.data?.scenes || [])
      const j = await api(`/v1/projects/${p.id}/jobs`, { method: 'POST', body: JSON.stringify({ action: 'run' }) })
      setJobId(j.id); poll(j.id)
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function poll(id: string) {
    const tick = async () => {
      try {
        const j = await api(`/v1/jobs/${id}`)
        setJob(j)
        if (j.render_url) setRenderUrl(j.render_url)
        if (j.data?.scenes) setScenes(j.data.scenes)
        if (j.state === 'RUNNING' || j.state === 'PENDING') setTimeout(tick, 2000)
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    }
    tick()
  }

  async function resume() {
    if (!jobId) return
    if (browser) { await resumeJob(jobId, (jj) => setJob({ ...jj })); return }
    try { await api(`/v1/jobs/${jobId}/resume`, { method: 'POST' }); poll(jobId) }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function sendEdit() {
    if (!projectId || !chatMsg) return
    if (browser) {
      try {
        const p = getProject(projectId)!; const r = applyChatEdit(p, chatMsg)
        setProject(p); setScenes([...p.scenes]); setReply(r.reply); setChatMsg('')
      } catch (e: any) { setReply(e.message || 'ত্রুটি') }
      return
    }
    try {
      const r = await api(`/v1/projects/${projectId}/chat`, { method: 'POST', body: JSON.stringify({ message: chatMsg }) })
      setReply(r.reply || ''); setChatMsg('')
      if (r.data?.scenes) setScenes(r.data.scenes)
    } catch (e: any) { setReply(e.message || BACKEND_NOTE) }
  }

  async function doRender() {
    if (!project || rendering) return
    setRendering(true)
    try {
      const r = await renderProjectVideo(project, () => {})
      setRenderUrl(r.url)
      setRenderNote(r.note)
    } catch (e: any) { setMsg(e.message || 'রেন্ডার ব্যর্থ') }
    finally { setRendering(false) }
  }

  return (
    <div>
      <h2>স্টুডিও</h2>
      <div style={{display:'flex',alignItems:'center',gap:12,marginBottom:12}}>
        <img src="/ai-video-studio/presenter.jpg" alt="ছায়া" style={{width:60,height:80,objectFit:'cover',borderRadius:8}} />
        <div style={{color:'#888',fontSize:13}}>স্থায়ী উপস্থাপক: ছায়া (Chhaya) {browser ? '— ব্রাউজার মোড' : ''}</div>
      </div>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card">
        <label>বিষয় (Topic)</label>
        <input value={topic} onChange={e => setTopic(e.target.value)} placeholder="বিষয় লিখুন" />
        <div className="row">
          <input type="number" value={minutes} onChange={e => setMinutes(Number(e.target.value))} min={1} max={180} />
          <select value={aspect} onChange={e => setAspect(e.target.value)}>
            <option value="16:9">16:9 (Landscape)</option>
            <option value="9:16">9:16 (Portrait)</option>
          </select>
        </div>
        <label>নির্দেশনা (Instructions)</label>
        <textarea value={instructions} onChange={e => setInstructions(e.target.value)} placeholder="বিশেষ নির্দেশনা..." rows={3} />
        <button onClick={createAndRun}>তৈরি করুন ও চালান</button>
      </div>

      {job && (
        <div className="card">
          <div>অবস্থা: <b>{job.state}</b></div>
          {job.state !== 'COMPLETED' && job.state !== 'RUNNING' && <button onClick={resume}>চালিয়ে যান (Resume)</button>}
          <div style={{marginTop:8}}>
            {STEPS.map(s => (
              <div key={s} style={{display:'flex',justifyContent:'space-between',padding:'2px 0',fontSize:13}}>
                <span>{BN_STEPS[s]}</span>
                <span style={{color: job.steps?.[s]?.status==='done'?'#4f4':job.steps?.[s]?.status==='running'?'#ff4':'#888'}}>
                  {job.steps?.[s]?.status || 'pending'} {job.steps?.[s]?.summary || ''}
                </span>
              </div>
            ))}
          </div>
          {job.checkpoint && <div style={{marginTop:8,color:'#888',fontSize:12}}>Checkpoint: {job.checkpoint.project_id} / {job.checkpoint.step}</div>}
        </div>
      )}

      {scenes.length > 0 && (
        <div className="card">
          <h3>দৃশ্য তালিকা ({scenes.length})</h3>
          <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fill,minmax(180px,1fr))',gap:8}}>
            {scenes.map((s:any,i:number) => (
              <div key={i} style={{border:'1px solid #333',borderRadius:8,padding:8,fontSize:12}}>
                <div style={{fontWeight:'bold'}}>দৃশ্য {s.scene_id || i+1}: {s.title}</div>
                <div style={{color:'#aaa',marginTop:4}}>{(s.narration||'').slice(0,80)}...</div>
                {s.visual_query && <div style={{color:'#6af',marginTop:4,fontSize:11}}>🔍 {s.visual_query}</div>}
              </div>
            ))}
          </div>
        </div>
      )}

      {browser && scenes.length > 0 && (
        <div className="card">
          <button onClick={doRender} disabled={rendering}>{rendering ? 'রেন্ডার হচ্ছে...' : 'ভিডিও রেন্ডার করুন (WebM)'}</button>
          <div style={{fontSize:12,color:'#888',marginTop:6}}>ব্রাউজারে canvas + MediaRecorder দিয়ে ভিডিও তৈরি হবে।</div>
        </div>
      )}

      {renderUrl && (
        <div className="card">
          <h3>রেন্ডার আউটপুট</h3>
          <video src={renderUrl} controls style={{width:'100%',maxHeight:400}} />
          <a href={renderUrl} download="studio.webm" style={{display:'inline-block',marginTop:8}}>ডাউনলোড</a>
          {renderNote && <div style={{marginTop:6,color:'#888',fontSize:12}}>{renderNote}</div>}
        </div>
      )}

      {projectId && (
        <div className="card">
          <h3>চ্যাট সম্পাদনা (Chat Edit)</h3>
          <textarea value={chatMsg} onChange={e => setChatMsg(e.target.value)} placeholder="scene 3 replace, scene 4 সরাও, ভয়েস ৫% ধীর করো, এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার..." rows={2} />
          <button onClick={sendEdit}>পাঠান</button>
          {reply && <div style={{marginTop:8,color:'#4f4',fontSize:13}}>{reply}</div>}
        </div>
      )}

      {!browser && <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>}
    </div>
  )
}