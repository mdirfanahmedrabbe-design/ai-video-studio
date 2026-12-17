import { useState, useEffect } from 'react'
import { api } from '../lib/api'
import { isBrowserMode } from '../lib/mode'
import useSkills from '../hooks/useSkills'

const BACKEND_NOTE = 'ব্যাকএন্ড সার্ভার ছাড়া স্কিল তালিকা, টেস্ট ও কাস্টম স্কিল ব্যবস্থাপনা করা যাবে না।'
const UNSAFE_PERMS = ['shell.exec', 'fs.write', 'net.raw', 'process.spawn']

export default function Skills() {
  const browser = isBrowserMode()
  const { skills: builtinSkills, loading } = useSkills()
  const [skills, setSkills] = useState<any[]>([])
  const [categories, setCategories] = useState<any>({})
  const [total, setTotal] = useState(0)
  const [filterCat, setFilterCat] = useState('')
  const [msg, setMsg] = useState('')
  const [manifest, setManifest] = useState('')
  const [customSkills, setCustomSkills] = useState<any[]>([])
  const [enabled, setEnabled] = useState<Record<string, boolean>>({})

  useEffect(() => {
    if (browser) {
      const cats: any = {}
      for (const s of builtinSkills) cats[s.cat] = (cats[s.cat] || 0) + 1
      const norm = builtinSkills.map((s: any) => ({ id: s.id, name: { bn: s.name }, category: s.cat, description: { bn: '' }, agent_types: [], builtin: true, enabled: enabled[s.id] !== false }))
      setSkills(norm)
      setCategories(cats)
      setTotal(norm.length)
      setCustomSkills(loadCustom())
    } else {
      loadBackend()
    }
  }, [browser, builtinSkills.length])

  function loadCustom(): any[] { try { return JSON.parse(localStorage.getItem('bs_custom_skills') || '[]') } catch { return [] } }
  function saveCustom(list: any[]) { localStorage.setItem('bs_custom_skills', JSON.stringify(list)); setCustomSkills(list) }

  async function loadBackend() {
    try {
      const d = await api('/v1/skills')
      setSkills(d.skills || []); setCategories(d.categories || {}); setTotal(d.total || 0)
      try { const cs = await api('/v1/skills/custom/export'); setCustomSkills(cs.skills || []) } catch {}
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function toggle(id: string, en: boolean) {
    if (browser) {
      const e = { ...enabled, [id]: en }; setEnabled(e); localStorage.setItem('bs_skill_enabled', JSON.stringify(e))
      setSkills(skills.map(s => s.id === id ? { ...s, enabled: en } : s))
      return
    }
    try { await api(`/v1/skills/${id}/toggle`, { method: 'POST', body: JSON.stringify({ enabled: en }) }); loadBackend() }
    catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  async function testSkill(id: string) {
    if (browser) { setMsg(`${id}: (browser mode) schema only`); return }
    try {
      const r = await api(`/v1/skills/${id}/test`, { method: 'POST' })
      setMsg(`${id}: ${r.passed ? 'PASS' : 'FAIL'}`)
    } catch (e: any) { setMsg(e.message || BACKEND_NOTE) }
  }

  function createCustom() {
    let m: any
    try { m = JSON.parse(manifest) } catch { setMsg('Manifest JSON পার্স করা যায়নি।'); return }
    const perms = m.permissions || []
    if (perms.some((p: string) => UNSAFE_PERMS.includes(p))) { setMsg('অনিরাপদ permission পাওয়া গেছে — প্রত্যাখ্যাত।'); return }
    const list = loadCustom(); list.unshift(m); saveCustom(list)
    setMsg('কাস্টম স্কিল তৈরি হয়েছে।'); setManifest('')
  }

  function deleteCustom(id: string) {
    if (browser) { saveCustom(loadCustom().filter((s: any) => s.id !== id)); return }
    (async () => { try { await api(`/v1/skills/${id}`, { method: 'DELETE' }); loadBackend() } catch (e: any) { setMsg(e.message || BACKEND_NOTE) } })()
  }

  function exportCustom() {
    const data = browser ? loadCustom() : customSkills
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'custom_skills.json'; a.click(); URL.revokeObjectURL(url)
  }

  const filtered = filterCat ? skills.filter((s: any) => (s.category || s.cat) === filterCat) : skills

  return (
    <div>
      <h2>স্কিল (Skills)</h2>
      {msg && <div className="card" style={{ color: '#f88' }}>{msg}</div>}
      {loading && browser && <div className="card">লোড হচ্ছে...</div>}
      <div className="card">
        <div>মোট স্কিল: <b>{total || skills.length}</b> | বিল্ট-ইন: <b>{skills.filter((s:any)=>s.builtin!==false).length}</b></div>
        <div style={{marginTop:8}}>
          <label>ক্যাটাগরি ফিল্টার: </label>
          <select value={filterCat} onChange={e => setFilterCat(e.target.value)}>
            <option value="">সব</option>
            {Object.keys(categories).map(c => <option key={c} value={c}>{c} ({categories[c]})</option>)}
          </select>
        </div>
      </div>
      <div className="card">
        <h3>বিল্ট-ইন স্কিল তালিকা</h3>
        <div style={{maxHeight:400,overflow:'auto'}}>
          {filtered.slice(0,200).map((s:any) => (
            <div key={s.id} style={{borderBottom:'1px solid #222',padding:'6px 0',fontSize:12}}>
              <div style={{display:'flex',justifyContent:'space-between'}}>
                <div>
                  <b>{s.id}</b> <span style={{color:'#888'}}>({s.category || s.cat})</span>
                  <div style={{color:'#aaa'}}>{s.description?.bn || s.name?.bn || s.name}</div>
                  {s.agent_types?.length > 0 && <div style={{color:'#6af',fontSize:11}}>Agents: {s.agent_types.join(', ')}</div>}
                </div>
                <div style={{display:'flex',gap:4,flexShrink:0}}>
                  {!browser && <button onClick={() => testSkill(s.id)} style={{fontSize:11}}>টেস্ট</button>}
                  <button onClick={() => toggle(s.id, !(s.enabled!==false))} style={{fontSize:11}}>{s.enabled===false ? 'চালু' : 'বন্ধ'}</button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="card">
        <h3>কাস্টম স্কিল সেন্টার</h3>
        <p style={{fontSize:12,color:'#888'}}>Manifest JSON (id, name, version, description, agent_types, inputs, outputs, permissions, execution)</p>
        <textarea value={manifest} onChange={e => setManifest(e.target.value)} rows={8} placeholder='{"id":"custom.api.shout","name":"Shout","version":"1.0","description":"uppercase","agent_types":["script"],"inputs":{"type":"object","properties":{"text":{"type":"string","default":"a"}}},"outputs":{"type":"object","properties":{"text":{"type":"string"}}},"permissions":["text.read","text.transform"],"execution":{"mode":"declarative","op":"uppercase","timeout_ms":1000}}' />
        <div style={{display:'flex',gap:8,marginTop:8}}>
          <button onClick={createCustom}>তৈরি করুন</button>
          <button onClick={exportCustom}>এক্সপোর্ট</button>
        </div>
        {customSkills.length > 0 && (
          <div style={{marginTop:12}}>
            <h4>কাস্টম স্কিল ({customSkills.length})</h4>
            {customSkills.map((s:any) => (
              <div key={s.id} style={{display:'flex',justifyContent:'space-between',padding:'4px 0',fontSize:12}}>
                <span>{s.id} — {s.name}</span>
                <button onClick={() => deleteCustom(s.id)} style={{fontSize:11,background:'#422'}}>মুছুন</button>
              </div>
            ))}
          </div>
        )}
      </div>
      {!browser && <div className="card" style={{ color: '#888', fontSize: 13 }}>{BACKEND_NOTE}</div>}
    </div>
  )
}