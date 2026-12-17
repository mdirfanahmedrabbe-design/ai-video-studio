import { useState } from 'react'
import { api } from '../lib/api'
import { isBrowserMode } from '../lib/mode'
import { getProject, updateProject } from '../lib/browserStudio'
import { uid } from '../lib/storage'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া ওভারলে তৈরি, সম্পাদনা ও প্রিভিউ করা যাবে না।'
const ANCHORS = ['top_left','top_right','top_center','center','bottom_left','bottom_right','bottom_center']

export default function Overlays() {
  const browser = isBrowserMode()
  const [projectId, setProjectId] = useState('')
  const [overlays, setOverlays] = useState<any[]>([])
  const [msg, setMsg] = useState('')
  const [type, setType] = useState('animated_counter')
  const [text, setText] = useState('')
  const [value, setValue] = useState(71)
  const [suffix, setSuffix] = useState('%')
  const [anchor, setAnchor] = useState('top_right')
  const [sceneId, setSceneId] = useState(1)

  function loadOverlays() {
    if (!projectId) { setMsg('প্রজেক্ট ID দিন।'); return }
    if (browser) {
      const p = getProject(projectId)
      if (!p) { setMsg('প্রজেক্ট পাওয়া যায়নি।'); return }
      setOverlays(p.overlays || [])
      return
    }
    (async () => {
      try {
        const p = await api(`/v1/projects/${projectId}`)
        setOverlays(p.data?.overlays || [])
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    })()
  }

  function addOverlay() {
    if (!projectId) { setMsg('প্রজেক্ট ID দিন।'); return }
    const overlay: any = { id: uid('ov'), type, scene_id: sceneId, anchor, text, language: 'bn', custom: true }
    if (type === 'animated_counter') { overlay.value = value; overlay.suffix = suffix; overlay.frames = 12; overlay.start_ms = 0; overlay.duration_ms = 3000 }
    if (browser) {
      const p = getProject(projectId); if (!p) { setMsg('প্রজেক্ট পাওয়া যায়নি।'); return }
      p.overlays = p.overlays || []; p.overlays.push(overlay); updateProject(p); setOverlays(p.overlays); setMsg('ওভারলে যোগ হয়েছে।'); return
    }
    (async () => {
      try {
        await api(`/v1/projects/${projectId}/overlays`, { method: 'POST', body: JSON.stringify(overlay) })
        setMsg('ওভারলে যোগ হয়েছে।'); loadOverlays()
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    })()
  }

  function removeOverlay(id: string) {
    if (browser) {
      const p = getProject(projectId); if (!p) return
      p.overlays = (p.overlays || []).filter((o: any) => o.id !== id); updateProject(p); setOverlays(p.overlays); return
    }
    (async () => {
      try { await api(`/v1/projects/${projectId}/overlays/${id}`, { method: 'DELETE' }); loadOverlays() }
      catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    })()
  }

  return (
    <div>
      <h2>ওভারলে / টেক্সট অ্যানিমেশন</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card">
        <label>প্রজেক্ট ID</label>
        <div className="row">
          <input value={projectId} onChange={e => setProjectId(e.target.value)} placeholder="proj_xxx" />
          <button onClick={loadOverlays}>লোড</button>
        </div>
      </div>
      <div className="card">
        <h3>নতুন ওভারলে যোগ করুন</h3>
        <div className="row">
          <select value={type} onChange={e => setType(e.target.value)}>
            <option value="animated_counter">অ্যানিমেটেড কাউন্টার</option>
            <option value="quote_card">কোট কার্ড</option>
            <option value="text">টেক্সট</option>
            <option value="lower_third">লোয়ার থার্ড</option>
          </select>
          <input type="number" value={sceneId} onChange={e => setSceneId(Number(e.target.value))} placeholder="দৃশ্য #" style={{width:80}} />
          <select value={anchor} onChange={e => setAnchor(e.target.value)}>
            {ANCHORS.map(a => <option key={a} value={a}>{a}</option>)}
          </select>
        </div>
        <input value={text} onChange={e => setText(e.target.value)} placeholder="টেক্সট" />
        {type === 'animated_counter' && (
          <div className="row">
            <input type="number" value={value} onChange={e => setValue(Number(e.target.value))} placeholder="মান" />
            <input value={suffix} onChange={e => setSuffix(e.target.value)} placeholder="সাফিক্স (%)" style={{width:80}} />
          </div>
        )}
        {type === 'animated_counter' && (
          <div style={{margin:'12px 0',padding:16,background:'#000',borderRadius:8,textAlign:'right'}}>
            <div style={{fontSize:32,fontWeight:'bold',color:'#4f4'}}>{value}{suffix}</div>
            <div style={{fontSize:12,color:'#aaa'}}>{text || 'সংখ্যাটি'}</div>
          </div>
        )}
        <button onClick={addOverlay}>যোগ করুন</button>
      </div>
      <div className="card">
        <h3>বিদ্যমান ওভারলে ({overlays.length})</h3>
        {overlays.length === 0 && <div style={{color:'#888'}}>কোনো ওভারলে নেই।</div>}
        {overlays.map((o:any) => (
          <div key={o.id} style={{border:'1px solid #333',borderRadius:8,padding:8,marginBottom:8,fontSize:12}}>
            <div style={{display:'flex',justifyContent:'space-between'}}>
              <div>
                <b>{o.type}</b> — দৃশ্য {o.scene_id} — {o.anchor}
                {o.type === 'animated_counter' && <span> — {o.value}{o.suffix}</span>}
                {o.text && <div style={{color:'#aaa'}}>{o.text}</div>}
              </div>
              <button onClick={() => removeOverlay(o.id)} style={{background:'#422',fontSize:11}}>মুছুন</button>
            </div>
          </div>
        ))}
      </div>
      {!browser && <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>}
    </div>
  )
}