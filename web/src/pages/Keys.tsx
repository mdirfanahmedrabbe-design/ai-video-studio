import { useState, useEffect } from 'react'
import { api } from '../lib/api'
import { isBrowserMode } from '../lib/mode'
import { listKeys, addKey, deleteKey, getConsent, setConsent as saveConsent, getAgentModels, setAgentModel, testKey } from '../lib/browserKeys'

const AGENTS = ['research','script','scene','visual','quality','orchestrator']
const BN_AGENTS: Record<string,string> = { research:'গবেষণা', script:'স্ক্রিপ্ট', scene:'দৃশ্য', visual:'ভিজ্যুয়াল', quality:'গুণমান', orchestrator:'অর্কেস্ট্রেটর' }
const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া কী সংরক্ষণ, পরীক্ষা ও মডেল নির্বাচন করা যাবে না।'

export default function Keys() {
  const browser = isBrowserMode()
  const [keys, setKeys] = useState<any[]>([])
  const [consent, setConsent] = useState(false)
  const [agentModels, setAgentModels] = useState<any>({})
  const [newKey, setNewKey] = useState('')
  const [newLabel, setNewLabel] = useState('')
  const [newTier, setNewTier] = useState('free')
  const [msg, setMsg] = useState('')
  const [testing, setTesting] = useState<string | null>(null)

  async function load() {
    if (browser) {
      setKeys(listKeys()); setConsent(getConsent()); setAgentModels(getAgentModels()); return
    }
    try {
      const d = await api('/v1/keys')
      setKeys(d.keys || []); setConsent(!!d.paid_consent); setAgentModels(d.agent_models || {})
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }
  useEffect(() => { load() }, [])

  async function addKeyFn() {
    if (!newKey.trim()) return
    if (browser) {
      addKey(newKey, newLabel, newTier); setNewKey(''); setNewLabel(''); load(); return
    }
    try {
      await api('/v1/keys', { method: 'POST', body: JSON.stringify({ api_key: newKey, label: newLabel || 'Gemini Key', tier: newTier }) })
      setNewKey(''); setNewLabel(''); load()
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function testKeyFn(id: string) {
    setTesting(id)
    if (browser) {
      try { const r = await testKey(id); setMsg(`${id}: ${r.status} ${r.detail}`); load() }
      catch (e: any) { setMsg(e.message) }
      finally { setTesting(null) }
      return
    }
    try {
      const r = await api(`/v1/keys/${id}/test`, { method: 'POST' })
      setMsg(`${r.detail || r.status}`); load()
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    finally { setTesting(null) }
  }

  async function deleteKeyFn(id: string) {
    if (browser) { deleteKey(id); load(); return }
    try { await api(`/v1/keys/${id}`, { method: 'DELETE' }); load() }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  function toggleConsent() {
    if (browser) { const v = !consent; saveConsent(v); setConsent(v); return }
    (async () => {
      try {
        const r = await api('/v1/keys/consent', { method: 'PUT', body: JSON.stringify({ enabled: !consent }) })
        setConsent(!!r.paid_consent)
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    })()
  }

  function saveAgentModel(agent: string) {
    if (browser) { setAgentModel(agent, agentModels[agent]?.model || 'gemini-2.0-flash', agentModels[agent]?.key_id || null); load(); return }
    (async () => {
      try {
        await api(`/v1/keys/agents/${agent}`, { method: 'PUT', body: JSON.stringify({ model: agentModels[agent]?.model || 'gemini-2.0-flash', key_id: agentModels[agent]?.key_id || null }) })
        load()
      } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
    })()
  }

  return (
    <div>
      <h2>কী ম্যানেজার (Gemini Keys)</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      <div className="card" style={{ background: '#1a2a1a', border: '1px solid #2a4a2a' }}>
        <h3>গুরুত্বপূর্ণ নোট</h3>
        <ul style={{ fontSize: 13, lineHeight: 1.6 }}>
          <li>কী পরিবর্তন কখনোই উপস্থাপকের ভয়েস, স্ক্রিপ্ট, দৃশ্য বা টাইমলাইন পরিবর্তন করে না।</li>
          <li>Paid API ব্যবহারের আগে আপনার সম্মতি নেওয়া হবে।</li>
          <li>কী স্যুইচিং Google-এর সীমা (rate limit) বাইপাস করতে পারে না।</li>
          <li>{browser ? 'কী শুধু এই ডিভাইসে সংরক্ষিত, শুধু Google-এর API-তে পাঠানো হয়।' : 'API কী এনক্রিপ্টেড অবস্থায় সংরক্ষিত।'}</li>
        </ul>
      </div>
      <div className="card">
        <h3>নতুন কী যোগ করুন</h3>
        <input value={newKey} onChange={e => setNewKey(e.target.value)} placeholder="Gemini API Key (AIza...)" type="password" />
        <input value={newLabel} onChange={e => setNewLabel(e.target.value)} placeholder="লেবেল (ঐচ্ছিক)" />
        <select value={newTier} onChange={e => setNewTier(e.target.value)}>
          <option value="free">Free</option>
          <option value="paid">Paid</option>
        </select>
        <button onClick={addKeyFn}>কী যোগ করুন</button>
      </div>
      <div className="card">
        <h3>Paid-tier সম্মতি</h3>
        <label>
          <input type="checkbox" checked={consent} onChange={toggleConsent} />
          {' '}Paid-tier মডেল ব্যবহারের অনুমতি দিন
        </label>
      </div>
      <div className="card">
        <h3>সংরক্ষিত কীসমূহ ({keys.length})</h3>
        {keys.length === 0 && <div style={{color:'#888'}}>কোনো কী নেই। উপরে যোগ করুন।</div>}
        {keys.map((k:any) => (
          <div key={k.id} style={{border:'1px solid #333',borderRadius:8,padding:10,marginBottom:8}}>
            <div style={{display:'flex',justifyContent:'space-between',alignItems:'center'}}>
              <div>
                <b>{k.label}</b> <span style={{color:'#888',fontSize:12}}>({k.masked_key})</span>
                <div style={{fontSize:12,color:'#aaa'}}>Tier: {k.tier} | Status: <span style={{color: k.status==='ACTIVE'?'#4f4':k.status==='COOLDOWN'?'#ff4':'#f88'}}>{k.status}</span></div>
                {k.models?.length > 0 && <div style={{fontSize:11,color:'#6af'}}>Models: {k.models.slice(0,6).join(', ')}</div>}
                {k.last_error && <div style={{fontSize:11,color:'#f88'}}>{k.last_error}</div>}
              </div>
              <div style={{display:'flex',gap:6}}>
                <button onClick={() => testKeyFn(k.id)} disabled={testing===k.id}>{testing===k.id ? 'পরীক্ষা হচ্ছে...' : 'পরীক্ষা'}</button>
                <button onClick={() => deleteKeyFn(k.id)} style={{background:'#422'}}>মুছুন</button>
              </div>
            </div>
          </div>
        ))}
      </div>
      <div className="card">
        <h3>এজেন্ট-ভিত্তিক মডেল নির্বাচন</h3>
        {AGENTS.map(a => (
          <div key={a} style={{display:'flex',gap:8,alignItems:'center',marginBottom:6}}>
            <span style={{width:120}}>{BN_AGENTS[a]}</span>
            <input value={agentModels[a]?.model || ''} onChange={e => setAgentModels({...agentModels, [a]: {...(agentModels[a]||{}), model: e.target.value}})} placeholder="gemini-2.0-flash" style={{flex:1}} />
            <select value={agentModels[a]?.key_id || ''} onChange={e => setAgentModels({...agentModels, [a]: {...(agentModels[a]||{}), key_id: e.target.value}})}>
              <option value="">Auto</option>
              {keys.map((k:any) => <option key={k.id} value={k.id}>{k.label}</option>)}
            </select>
            <button onClick={() => saveAgentModel(a)}>সংরক্ষণ</button>
          </div>
        ))}
      </div>
      {!browser && <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>}
    </div>
  )
}