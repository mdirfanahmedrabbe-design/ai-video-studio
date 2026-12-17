import { useState, useEffect } from 'react'
import { api } from '../lib/api'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া মিডিয়া লাইব্রেরি, লাইসেন্স যাচাই ও ক্রেডিট তালিকা দেখা যাবে না।'

export default function Media() {
  const [assets, setAssets] = useState<any[]>([])
  const [credits, setCredits] = useState<any[]>([])
  const [msg, setMsg] = useState('')

  async function load() {
    try {
      const d = await api('/v1/media/library')
      setAssets(d.assets || [])
      setCredits(d.credits || [])
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  useEffect(() => { load() }, [])

  return (
    <div>
      <h2>মিডিয়া (Media)</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}

      <div className="card" style={{ background: '#2a1a1a', border: '1px solid #4a2a2a' }}>
        <h3>ফ্রি-স্টক-অনলি নিয়ম</h3>
        <p style={{ fontSize: 13 }}>শুধুমাত্র ফ্রি স্টক মিডিয়া ব্যবহার করা হবে। প্রতিটি অ্যাসেটের লাইসেন্স যাচাই করা হয়। কমার্শিয়াল ব্যবহার, অ্যাট্রিবিউশন ও পরিবর্তনের অনুমতি AssetLicense রেকর্ডে সংরক্ষিত।</p>
      </div>

      <div className="card">
        <h3>AssetLicense রেকর্ড ফিল্ড</h3>
        <div style={{ fontSize: 12, color: '#aaa', lineHeight: 1.8 }}>
          source_name, source_url, creator, license_name, commercial_use, attribution_required, modification_allowed, restrictions, downloaded_at, project_id, verified_at
        </div>
      </div>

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
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <h3>ক্রেডিট / অ্যাট্রিবিউশন তালিকা ({credits.length})</h3>
        {credits.length === 0 && <div style={{color:'#888'}}>কোনো ক্রেডিট নেই।</div>}
        {credits.map((c:any,i:number) => (
          <div key={i} style={{fontSize:12,padding:'4px 0',borderBottom:'1px solid #222'}}>
            {c.creator} — {c.license_name} ({c.source_name})
          </div>
        ))}
      </div>

      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}
