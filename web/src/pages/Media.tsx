import { useState, useEffect } from 'react'
import { api } from '../lib/api'
import { isBrowserMode } from '../lib/mode'
import { loadJSON, saveJSON, uid } from '../lib/storage'

const MEDIA_KEY = 'bs_media'
const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া মিডিয়া লাইব্রেরি, লাইসেন্স যাচাই ও ক্রেডিট তালিকা দেখা যাবে না।'

export default function Media() {
  const browser = isBrowserMode()
  const [assets, setAssets] = useState<any[]>([])
  const [credits, setCredits] = useState<any[]>([])
  const [msg, setMsg] = useState('')

  function loadLocal() {
    const a = loadJSON<any[]>(MEDIA_KEY, [])
    setAssets(a)
    setCredits(a.map((x:any) => ({ creator: x.creator, license_name: x.license_name, source_name: x.source_name })))
  }

  async function loadBackend() {
    try {
      const d = await api('/v1/media/library')
      setAssets(d.assets || []); setCredits(d.credits || [])
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  useEffect(() => { browser ? loadLocal() : loadBackend() }, [])

  function onUpload(e: any) {
    const file = e.target.files?.[0]; if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const rec = {
        id: uid('asset'), source_name: file.name, source_url: '', creator: 'local', license_name: 'local-upload',
        commercial_use: false, attribution_required: false, modification_allowed: true, restrictions: 'local device only',
        downloaded_at: new Date().toISOString(), project_id: '', verified_at: new Date().toISOString(),
        data_url: reader.result
      }
      const list = loadJSON<any[]>(MEDIA_KEY, []); list.unshift(rec); saveJSON(MEDIA_KEY, list); loadLocal()
      setMsg('মিডিয়া যোগ হয়েছে (লাইসেন্স রেকর্ড সহ)।')
    }
    reader.readAsDataURL(file)
  }

  return (
    <div>
      <h2>মিডিয়া (Media)</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card" style={{ background: '#2a1a1a', border: '1px solid #4a2a2a' }}>
        <h3>ফ্রি-স্টক-অনলি নিয়ম</h3>
        <p style={{ fontSize: 13 }}>শুধুমাত্র ফ্রি স্টক মিডিয়া ব্যবহার করা হবে। প্রতিটি অ্যাসেটের লাইসেন্স যাচাই করা হয়।</p>
      </div>
      <div className="card">
        <h3>AssetLicense রেকর্ড ফিল্ড</h3>
        <div style={{ fontSize: 12, color: '#aaa', lineHeight: 1.8 }}>source_name, source_url, creator, license_name, commercial_use, attribution_required, modification_allowed, restrictions, downloaded_at, project_id, verified_at</div>
      </div>
      {browser && (
        <div className="card">
          <h3>লোকাল মিডিয়া যোগ করুন</h3>
          <input type="file" accept="image/*,video/*" onChange={onUpload} />
        </div>
      )}
      <div className="card">
        <h3>মিডিয়া লাইব্রেরি ({assets.length})</h3>
        {assets.length === 0 && <div style={{color:'#888'}}>কোনো অ্যাসেট নেই।</div>}
        <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fill,minmax(200px,1fr))',gap:8}}>
          {assets.map((a:any,i:number) => (
            <div key={i} style={{border:'1px solid #333',borderRadius:8,padding:8,fontSize:12}}>
              <div style={{fontWeight:'bold'}}>{a.source_name || a.id}</div>
              <div style={{color:'#aaa'}}>{a.creator}</div>
              <div style={{color:'#6af',fontSize:11}}>{a.license_name}</div>
              <div style={{fontSize:11}}>Commercial: {a.commercial_use ? 'হ্যাঁ' : 'না'} | Attribution: {a.attribution_required ? 'হ্যাঁ' : 'না'}</div>
              {a.data_url && <img src={a.data_url} alt="" style={{width:'100%',marginTop:6,borderRadius:4}} />}
            </div>
          ))}
        </div>
      </div>
      <div className="card">
        <h3>ক্রেডিট / অ্যাট্রিবিউশন তালিকা ({credits.length})</h3>
        {credits.length === 0 && <div style={{color:'#888'}}>কোনো ক্রেডিট নেই।</div>}
        {credits.map((c:any,i:number) => (
          <div key={i} style={{fontSize:12,padding:'4px 0',borderBottom:'1px solid #222'}}>{c.creator} — {c.license_name} ({c.source_name})</div>
        ))}
      </div>
      {!browser && <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>}
    </div>
  )
}