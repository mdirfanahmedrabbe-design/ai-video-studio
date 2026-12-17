const BASE = (import.meta as any).env?.VITE_API_BASE || 'http://localhost:8000'

export async function api(path: string, opts: RequestInit = {}) {
  let res: Response
  try {
    res = await fetch(BASE + path, {
      ...opts,
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) }
    })
  } catch (err) {
    throw new Error('ব্যাকএন্ড সার্ভারে সংযোগ পাওয়া যাচ্ছে না। কী ম্যানেজার, চ্যাট স্টুডিও, রেন্ডার, TTS ও জব চালানোর জন্য ব্যাকএন্ড প্রয়োজন। এই পাতার বিষয়বস্তু আপনি ব্যাকএন্ড ছাড়াই দেখতে পারেন।')
  }
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return res.json()
}