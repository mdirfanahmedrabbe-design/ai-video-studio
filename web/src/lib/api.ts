const BASE = (import.meta as any).env?.VITE_API_BASE || 'http://localhost:8000'

export async function api(path: string, opts: RequestInit = {}) {
  let res: Response
  try {
    res = await fetch(BASE + path, {
      ...opts,
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) }
    })
  } catch (err) {
    throw new Error('ব্যাকএন্ড সার্ভারে সংযোগ পাওয়া যাচ্ছে না। রেন্ডার, TTS, কী সংরক্ষণ ও জব চালানোর জন্য ব্যাকএন্ড প্রয়োজন। স্টুডিও, স্কিল ও উপস্থাপক আপনি এখানে পরিদর্শন করতে পারেন।')
  }
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return res.json()
}
