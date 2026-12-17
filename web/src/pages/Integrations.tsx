import { useState, useEffect } from 'react'
import { api } from '../lib/api'
import { getBackendUrl, setBackendUrl } from '../lib/mode'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া ইন্টিগ্রেশন সংযোগ ও MCP টুল ব্যবহার করা যাবে না।'

export default function Integrations() {
  const [backendUrl, setBackendUrlState] = useState(getBackendUrl())
  const [connectors, setConnectors] = useState<any[]>([])
  const [msg, setMsg] = useState('')

  async function load() {
    try {
      const d = await api('/v1/integrations')
      setConnectors(d.connectors || [])
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  useEffect(() => { load() }, [])

  return (
    <div>
      <h2>ইন্টিগ্রেশন (Integrations)</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card">
        <h3>ব্যাকএন্ড URL (ঐচ্ছিক)</h3>
        <p style={{fontSize:12,color:'#888'}}>খালি রাখলে ব্রাউজার মোড (লোকাল) চলবে। URL দিলে সেই সার্ভার ব্যবহার হবে।</p>
        <div className="row">
          <input value={backendUrl} onChange={e => setBackendUrlState(e.target.value)} placeholder="https://your-server.example.com" />
          <button onClick={() => { setBackendUrl(backendUrl); setMsg('সংরক্ষিত। পৃষ্ঠা রিলোড করুন।') }}>সংরক্ষণ</button>
        </div>
      </div>

      <div className="card" style={{ background: '#1a1a2a', border: '1px solid #2a2a4a' }}>
        <h3>সততার নোট</h3>
        <p style={{ fontSize: 13 }}>MCP, Composio ও OAuth (Google Drive, Dropbox) সংযোগের জন্য একটি ডিপ্লয় করা ব্যাকএন্ড সার্ভার প্রয়োজন। স্ট্যাটিক হোস্টিং (GitHub Pages) থেকে এগুলো কাজ করবে না। ক্রেডেনশিয়াল ছাড়া কোনো সংযোগ "connected" দাবি করা হয় না।</p>
      </div>

      <div className="card">
        <h3>কানেক্টর তালিকা</h3>
        {connectors.length === 0 && <div style={{color:'#888'}}>লোড হচ্ছে...</div>}
        {connectors.map((c:any) => (
          <div key={c.id} style={{border:'1px solid #333',borderRadius:8,padding:10,marginBottom:8}}>
            <div style={{display:'flex',justifyContent:'space-between'}}>
              <div>
                <b>{c.name?.bn || c.name?.en || c.id}</b>
                <div style={{fontSize:12,color:'#aaa'}}>{c.description?.bn || c.description?.en}</div>
                <div style={{fontSize:12,marginTop:4}}>
                  অবস্থা: <span style={{color: c.status==='connected'?'#4f4':c.status==='needs_credentials'?'#f88':'#ff4'}}>{c.status}</span>
                </div>
                {c.needs_credentials && c.required_env?.length > 0 && (
                  <div style={{fontSize:11,color:'#fa0',marginTop:4}}>Required env: {c.required_env.join(', ')}</div>
                )}
                {c.setup?.length > 0 && (
                  <div style={{fontSize:11,color:'#888',marginTop:4}}>
                    {c.setup.map((s:string,i:number) => <div key={i}>• {s}</div>)}
                  </div>
                )}
              </div>
              {c.connect_url && (
                <button onClick={() => { try { api(c.connect_url, {method:'POST'}) } catch {} }} disabled={c.needs_credentials}>
                  সংযোগ করুন
                </button>
              )}
            </div>
          </div>
        ))}
      </div>

      <div className="card">
        <h3>MCP টুল সার্ভার</h3>
        <p style={{fontSize:12,color:'#aaa'}}>Studio নিজেই একটি MCP টুল সার্ভার দেয়: POST /v1/mcp/rpc. টুল: studio.create_project, studio.get_job, studio.resume_job, studio.list_projects, studio.list_skills, studio.run_skill.</p>
      </div>

      <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>
    </div>
  )
}