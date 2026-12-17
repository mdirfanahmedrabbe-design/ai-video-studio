import { loadJSON, saveJSON, uid } from './storage'

const PROJECTS_KEY = 'bs_projects'
const JOBS_KEY = 'bs_jobs'

export interface Scene { scene_id: number; title: string; narration: string; visual_query: string; duration_ms: number }
export interface Overlay { id: string; type: string; scene_id: number; anchor: string; text: string; value?: number; suffix?: string }
export interface Project { id: string; topic: string; length_minutes: number; aspect_ratio: string; language: string; prompt: string; scenes: Scene[]; overlays: Overlay[]; voice_speed: number; created_at: number; data: any }
export interface Job { id: string; project_id: string; state: string; steps: Record<string, {status: string; summary: string}>; checkpoint: {project_id: string; step: string} | null; render_url: string | null; data: any }

const STEPS = ['research','fact_check','script','scene_plan','media','voice','overlays','edit','quality_check','render']
const BN: Record<string,string> = {research:'গবেষণা',fact_check:'তথ্য যাচাই',script:'স্ক্রিপ্ট',scene_plan:'দৃশ্য পরিকল্পনা',media:'মিডিয়া',voice:'ভয়েস',overlays:'ওভারলে',edit:'সম্পাদনা',quality_check:'গুণমান যাচাই',render:'রেন্ডার'}

function projects(): Project[] { return loadJSON<Project[]>(PROJECTS_KEY, []) }
function saveProjects(p: Project[]) { saveJSON(PROJECTS_KEY, p) }
function jobs(): Job[] { return loadJSON<Job[]>(JOBS_KEY, []) }
function saveJobs(j: Job[]) { saveJSON(JOBS_KEY, j) }

function genScenes(topic: string, minutes: number, _aspect: string, instructions: string): Scene[] {
  const count = Math.max(3, Math.round(minutes * 4))
  const per = Math.round((minutes * 60000) / count)
  const scenes: Scene[] = []
  for (let i = 1; i <= count; i++) {
    scenes.push({
      scene_id: i,
      title: `${topic} — দৃশ্য ${i}`,
      narration: `${topic} সম্পর্কে এটি ${i}-তম দৃশ্য। ${instructions ? instructions + '। ' : ''}এখানে মূল বিষয়বস্তু দেখানো হচ্ছে।`,
      visual_query: `${topic} scene ${i}`,
      duration_ms: per
    })
  }
  return scenes
}

export function createProject(input: { topic: string; length_minutes: number; aspect_ratio: string; language?: string; prompt?: string }): Project {
  const p: Project = {
    id: uid('proj'),
    topic: input.topic,
    length_minutes: input.length_minutes,
    aspect_ratio: input.aspect_ratio,
    language: input.language || 'bn',
    prompt: input.prompt || '',
    scenes: genScenes(input.topic, input.length_minutes, input.aspect_ratio, input.prompt || ''),
    overlays: [],
    voice_speed: 1,
    created_at: Date.now(),
    data: {}
  }
  const ps = projects(); ps.unshift(p); saveProjects(ps)
  return p
}

export function getProject(id: string): Project | null { return projects().find(p => p.id === id) || null }
export function updateProject(p: Project) {
  const ps = projects(); const i = ps.findIndex(x => x.id === p.id); if (i >= 0) { ps[i] = p; saveProjects(ps) }
}

export function createJob(projectId: string): Job {
  const j: Job = { id: uid('job'), project_id: projectId, state: 'PENDING', steps: {}, checkpoint: null, render_url: null, data: {} }
  for (const s of STEPS) j.steps[s] = { status: 'pending', summary: '' }
  const js = jobs(); js.unshift(j); saveJobs(js)
  return j
}
export function getJob(id: string): Job | null { return jobs().find(j => j.id === id) || null }
export function updateJob(j: Job) { const js = jobs(); const i = js.findIndex(x => x.id === j.id); if (i >= 0) { js[i] = j; saveJobs(js) } }

export async function runJob(jobId: string, onProgress?: (j: Job) => void): Promise<Job> {
  const j = getJob(jobId)!; const p = getProject(j.project_id)!
  j.state = 'RUNNING'
  for (const s of STEPS) {
    j.steps[s].status = 'running'; j.steps[s].summary = 'চলছে...'; updateJob(j); onProgress?.(j)
    await new Promise(r => setTimeout(r, 300))
    j.steps[s].status = 'done'; j.steps[s].summary = 'সম্পন্ন'
    j.checkpoint = { project_id: p.id, step: s }
    updateJob(j); onProgress?.(j)
  }
  j.state = 'COMPLETED'
  j.data = { scenes: p.scenes }
  updateJob(j); onProgress?.(j)
  return j
}

export async function resumeJob(jobId: string, onProgress?: (j: Job) => void): Promise<Job> {
  const j = getJob(jobId)!
  const cp = j.checkpoint
  const startIdx = cp ? STEPS.indexOf(cp.step) + 1 : 0
  j.state = 'RUNNING'
  for (let i = startIdx; i < STEPS.length; i++) {
    const s = STEPS[i]
    j.steps[s].status = 'running'; j.steps[s].summary = 'চলছে...'; updateJob(j); onProgress?.(j)
    await new Promise(r => setTimeout(r, 300))
    j.steps[s].status = 'done'; j.steps[s].summary = 'সম্পন্ন'
    j.checkpoint = { project_id: j.project_id, step: s }
    updateJob(j); onProgress?.(j)
  }
  j.state = 'COMPLETED'
  updateJob(j); onProgress?.(j)
  return j
}

// Chat edit
function toEnDigits(s: string): string { return s.replace(/[০-৯]/g, d => String('০১২৩৪৫৬৭৮৯'.indexOf(d))) }
function parseNum(tok: string): number { return parseInt(toEnDigits(tok), 10) }
export function parseCommands(msg: string): any[] {
  const text = toEnDigits(msg || '').replace(/\s+/g, ' ').trim()
  const low = text.toLowerCase()
  const ops: any[] = []
  let m = low.match(/(?:scene|shot|দৃশ্য)\s*#?\s*(\d+)\s*(?:কে\s*|টিকে\s*|টি\s*)?(?:replace|change|rewrite|redo|বদলাও|বদলে\s*দাও|বদল\s*করো|পাল্টাও|পরিবর্তন\s*করো|নতুন\s*করো)/) ||
           low.match(/(?:replace|change|rewrite|redo|বদলাও|বদলে\s*দাও|বদল\s*করো|পাল্টাও|পরিবর্তন\s*করো|নতুন\s*করো)\s*(?:scene|shot|দৃশ্য)\s*#?\s*(\d+)/)
  if (m) {
    const sid = parseNum(m[1])
    let desc = text.slice((m.index ?? 0) + m[0].length).trim()
    desc = desc.split(/(?:বাকি\s*সব|keep\s+everything|keep\s+the\s+rest|rest\s+same|everything\s+else)/i)[0].trim().replace(/^[:\s\-—,।]+/, '').trim()
    if (sid) ops.push({ op: 'replace_scene', scene_id: sid, description: desc })
  }
  m = low.match(/(?:scene|shot|দৃশ্য)\s*#?\s*(\d+)\s*(?:কে\s*|টিকে\s*|টি\s*)?(?:remove|delete|drop|cut|সরাও|সরিয়ে\s*দাও|মুছে\s*ফেলো|মুছে\s*দাও|বাদ\s*দাও|কেটে\s*দাও|বাতিল\s*করো)/) ||
       low.match(/(?:remove|delete|drop|cut|সরাও|সরিয়ে\s*দাও|মুছে\s*ফেলো|মুছে\s*দাও|বাদ\s*দাও|কেটে\s*দাও|বাতিল\s*করো)\s*(?:scene|shot|দৃশ্য)\s*#?\s*(\d+)/)
  if (m) {
    const sid = parseNum(m[1])
    if (sid) ops.push({ op: 'remove_scene', scene_id: sid })
  }
  if (/(?:ভয়েস|voice|গলা|কণ্ঠ|narration)/i.test(low)) {
    let pct: number | null = null
    let pm = low.match(/(\d+(?:\.\d+)?)\s*(?:%|percent|শতাংশ|পার্সেন্ট)/)
    if (pm) pct = parseFloat(pm[1])
    else { pm = low.match(/(?:by|দিয়ে)\s*(\d+(?:\.\d+)?)/); if (pm) pct = parseFloat(pm[1]) }
    if (pct !== null && pct > 0) {
      if (/(?:ধীর|আস্তে|slow)/i.test(low)) ops.push({ op: 'voice_speed', factor: Math.round((1 - pct/100)*10000)/10000, percent: pct, direction: 'slower' })
      else if (/(?:দ্রুত|fast|জোরে)/i.test(low)) ops.push({ op: 'voice_speed', factor: Math.round((1 + pct/100)*10000)/10000, percent: pct, direction: 'faster' })
    } else if (/(?:ধীর|আস্তে|slow)/i.test(low)) ops.push({ op: 'voice_speed', factor: 0.95, percent: 5, direction: 'slower' })
    else if (/(?:দ্রুত|fast|জোরে)/i.test(low)) ops.push({ op: 'voice_speed', factor: 1.05, percent: 5, direction: 'faster' })
  }
  if (/(?:কাউন্টার|counter)/i.test(low)) ops.push({ op: 'add_counter' })
  if (/(?:quote\s*card|কোট\s*কার্ড|উদ্ধৃতি\s*কার্ড)/i.test(low)) ops.push({ op: 'add_quote' })
  return ops
}

export function applyChatEdit(project: Project, msg: string): { reply: string; affected: string[] } {
  const ops = parseCommands(msg)
  if (ops.length === 0) return { reply: 'কমান্ড বোঝা যায়নি।', affected: [] }
  const affected: string[] = []
  const scenes = project.scenes
  for (const op of ops) {
    if (op.op === 'replace_scene') {
      const idx = scenes.findIndex(s => s.scene_id === op.scene_id)
      if (idx >= 0) {
        if (op.description) scenes[idx].narration = op.description
        scenes[idx].title = `${project.topic} — দৃশ্য ${op.scene_id} (edited)`
        affected.push('scene_plan','script','render')
      }
    } else if (op.op === 'remove_scene') {
      const i = scenes.findIndex(s => s.scene_id === op.scene_id)
      if (i >= 0) { scenes.splice(i, 1); scenes.forEach((s, k) => s.scene_id = k + 1); affected.push('scene_plan','script','render') }
    } else if (op.op === 'voice_speed') {
      project.voice_speed = (project.voice_speed || 1) * op.factor
      affected.push('voice','render')
    } else if (op.op === 'add_counter') {
      const m = toEnDigits(msg).match(/(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent)?/)
      const val = m ? parseFloat(m[1].replace(/,/g, '')) : 71
      const suffix = m && m[2] ? '%' : ''
      const ov: Overlay = { id: uid('ov'), type: 'animated_counter', scene_id: scenes[0]?.scene_id || 1, anchor: 'top_right', text: '', value: val, suffix }
      project.overlays = project.overlays || []; project.overlays.push(ov)
      affected.push('overlays','render')
    } else if (op.op === 'add_quote') {
      const ov: Overlay = { id: uid('ov'), type: 'quote_card', scene_id: scenes[0]?.scene_id || 1, anchor: 'center', text: msg.slice(0, 80) }
      project.overlays = project.overlays || []; project.overlays.push(ov)
      affected.push('overlays','render')
    }
  }
  project.scenes = scenes
  updateProject(project)
  const reply = ops.map(o => {
    if (o.op === 'replace_scene') return `দৃশ্য ${o.scene_id} বদলানো হয়েছে।`
    if (o.op === 'remove_scene') return `দৃশ্য ${o.scene_id} সরানো হয়েছে, বাকি সব অপরিবর্তিত।`
    if (o.op === 'voice_speed') return `ভয়েস ${o.percent}% ${o.direction === 'slower' ? 'ধীর' : 'দ্রুত'} করা হয়েছে।`
    if (o.op === 'add_counter') return 'অ্যানিমেটেড কাউন্টার যোগ হয়েছে।'
    if (o.op === 'add_quote') return 'কোট কার্ড যোগ হয়েছে।'
    return 'সম্পন্ন।'
  }).join(' ')
  return { reply, affected: Array.from(new Set(affected)) }
}

// Audio helpers for TTS
function splitSentences(text: string, maxChars = 170): string[] {
  const t = (text || '').replace(/\s+/g, ' ').trim()
  if (!t) return []
  const parts = t.split(/(?<=[।!?\.])\s+/)
  const out: string[] = []
  for (const part of parts) {
    const p = part.trim()
    if (!p) continue
    if (p.length <= maxChars) { out.push(p); continue }
    let remaining = p
    while (remaining.length > maxChars) {
      const window = remaining.slice(0, maxChars)
      let cut = Math.max(window.lastIndexOf(' '), window.lastIndexOf('।'), window.lastIndexOf(','))
      if (cut < 40) cut = maxChars - 1
      out.push(remaining.slice(0, cut + 1).trim())
      remaining = remaining.slice(cut + 1).trim()
    }
    if (remaining) out.push(remaining)
  }
  return out
}

function normalizeTts(text: string): string {
  let t = (text || '').replace(/[\u200b\u200c\u200d\ufeff]/g, '')
  t = t.replace(/%/g, ' শতাংশ')
  return t.replace(/\s+/g, ' ').trim()
}

function ttsUrl(text: string): string {
  const q = encodeURIComponent(normalizeTts(text))
  return `https://translate.google.com/translate_tts?ie=UTF-8&tl=bn&client=tw-ob&q=${q}&total=1&idx=0&textlen=${text.length}`
}

function estimateMs(text: string): number {
  const words = (text || '').trim().split(/\s+/).filter(Boolean).length
  return Math.round(Math.max(1, words) / 140 * 60000)
}

export async function renderProjectVideo(project: Project, onProgress?: (p: number) => void): Promise<{ url: string; note: string }> {
  const scenes = project.scenes
  const fps = 24
  const w = project.aspect_ratio === '9:16' ? 360 : 640
  const h = project.aspect_ratio === '9:16' ? 640 : 360
  const canvas = document.createElement('canvas')
  canvas.width = w; canvas.height = h
  const ctx = canvas.getContext('2d')!

  const sceneChunks: string[][] = scenes.map(s => splitSentences(s.narration || '').map(ttsUrl))

  const sceneDurations: number[] = []
  let audioOk = false
  for (let i = 0; i < scenes.length; i++) {
    const chunks = sceneChunks[i]
    let dur = scenes[i].duration_ms || 3000
    if (chunks.length > 0) {
      try {
        const a = document.createElement('audio')
        a.crossOrigin = 'anonymous'
        a.src = chunks[0]
        const d = await new Promise<number>((resolve, reject) => {
          const to = setTimeout(() => reject(new Error('timeout')), 8000)
          a.onloadedmetadata = () => { clearTimeout(to); resolve(isFinite(a.duration) ? a.duration * 1000 : 0) }
          a.onerror = () => { clearTimeout(to); reject(new Error('load fail')) }
        })
        if (d > 0) { dur = Math.max(dur, Math.round(d * chunks.length * 0.9)); audioOk = true }
      } catch { /* keep estimate */ }
    }
    if (!audioOk) dur = Math.max(dur, estimateMs(scenes[i].narration || ''))
    sceneDurations.push(dur)
  }

  const totalMs = sceneDurations.reduce((a, b) => a + b, 0)

  const canvasStream = canvas.captureStream(fps)
  let combined: MediaStream = canvasStream
  const audioEl = document.createElement('audio')
  audioEl.crossOrigin = 'anonymous'
  let audioStream: MediaStream | null = null
  try {
    const ae = audioEl as any
    if (typeof ae.captureStream === 'function') {
      audioStream = ae.captureStream()
      combined = new MediaStream()
      canvasStream.getVideoTracks().forEach(t => combined.addTrack(t))
      if (audioStream) audioStream.getAudioTracks().forEach(t => combined.addTrack(t))
    }
  } catch { combined = canvasStream }

  let mimeType = 'video/webm'
  if (!MediaRecorder.isTypeSupported(mimeType)) mimeType = ''
  const mr = new MediaRecorder(combined, mimeType ? { mimeType } : undefined)
  const recChunks: Blob[] = []
  mr.ondataavailable = e => { if (e.data.size > 0) recChunks.push(e.data) }
  const done = new Promise<Blob>(resolve => { mr.onstop = () => resolve(new Blob(recChunks, { type: 'video/webm' })) })
  mr.start(200)

  function drawScene(scene: Scene, _tInScene: number) {
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, w, h)
    const cx = w * 0.5, base = h * 0.95
    ctx.fillStyle = '#111'
    ctx.beginPath(); ctx.moveTo(cx - 60, base); ctx.lineTo(cx - 40, base - 180); ctx.lineTo(cx - 70, base - 260); ctx.lineTo(cx + 70, base - 260); ctx.lineTo(cx + 40, base - 180); ctx.lineTo(cx + 60, base); ctx.closePath(); ctx.fill()
    ctx.beginPath(); ctx.arc(cx, base - 270, 45, 0, Math.PI * 2); ctx.fill()
    ctx.strokeStyle = '#333'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(cx, base - 225); ctx.lineTo(cx, base - 195); ctx.stroke()
    ctx.fillStyle = '#000'; ctx.fillRect(cx - 50, base - 180, 100, 8)
    ctx.strokeStyle = '#111'; ctx.lineWidth = 12; ctx.lineCap = 'round'
    ctx.beginPath(); ctx.moveTo(cx - 40, base - 200); ctx.lineTo(cx - 110, base - 160); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(cx + 40, base - 200); ctx.lineTo(cx + 110, base - 160); ctx.stroke()
    ctx.fillStyle = '#000'; ctx.beginPath(); ctx.arc(cx, base - 270, 30, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#fff'; ctx.font = 'bold 16px sans-serif'; ctx.textAlign = 'center'
    ctx.fillText(scene.title, w/2, 30)
    ctx.font = '13px sans-serif'; ctx.textAlign = 'left'
    const words = scene.narration.split(' ')
    let line = '', y = h - 60
    for (const wd of words) {
      const test = line + wd + ' '
      if (ctx.measureText(test).width > w - 20) { ctx.fillText(line, 10, y); line = wd + ' '; y -= 16 }
      else line = test
    }
    ctx.fillText(line, 10, y)
    const ovs = (project.overlays || []).filter(o => !o.scene_id || o.scene_id === scene.scene_id)
    for (const o of ovs) {
      if (o.type === 'animated_counter') {
        const prog = Math.min(1, (elapsed - sceneStart) / 1500)
        const val = Math.round((o.value || 0) * prog)
        ctx.fillStyle = '#4f4'; ctx.font = 'bold 24px sans-serif'; ctx.textAlign = 'right'
        ctx.fillText(`${val}${o.suffix || ''}`, w - 10, 50)
        if (o.text) { ctx.fillStyle = '#aaa'; ctx.font = '11px sans-serif'; ctx.fillText(o.text, w - 10, 66) }
      }
    }
  }

  async function playSceneAudio(i: number) {
    if (!audioStream) return
    for (const url of sceneChunks[i]) {
      try {
        audioEl.src = url
        await new Promise<void>((resolve) => {
          const onEnd = () => { audioEl.removeEventListener('ended', onEnd); audioEl.removeEventListener('error', onErr); resolve() }
          const onErr = () => { audioEl.removeEventListener('ended', onEnd); audioEl.removeEventListener('error', onErr); resolve() }
          audioEl.addEventListener('ended', onEnd)
          audioEl.addEventListener('error', onErr)
          audioEl.play().catch(() => resolve())
        })
      } catch { /* skip chunk */ }
    }
  }

  let elapsed = 0
  let sceneStart = 0
  for (let i = 0; i < scenes.length; i++) {
    const scene = scenes[i]
    const dur = sceneDurations[i]
    sceneStart = elapsed
    const audioPromise = playSceneAudio(i)
    while (elapsed - sceneStart < dur) {
      const tInScene = elapsed - sceneStart
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, w, h)
      drawScene(scene, tInScene)
      onProgress?.(Math.round((elapsed / totalMs) * 100))
      await new Promise(r => setTimeout(r, 1000 / fps))
      elapsed += 1000 / fps
    }
    await audioPromise
  }

  mr.stop()
  const blob = await done
  const url = URL.createObjectURL(blob)
  const note = audioOk && audioStream
    ? 'অডিও সহ ভিডিও তৈরি হয়েছে।'
    : 'অডিও পাওয়া যায়নি; ভিডিও-অনলি এক্সপোর্ট। ব্রাউজার/নেটওয়ার্ক সীমাবদ্ধতা।'
  return { url, note }
}

export { STEPS, BN }