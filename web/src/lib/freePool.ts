function msgs(prompt: string, system?: string): { role: string; content: string }[] {
  const m: { role: string; content: string }[] = []
  if (system) m.push({ role: 'system', content: system })
  m.push({ role: 'user', content: prompt })
  return m
}

async function fetchJSON(url: string, body: any, timeout = 25000): Promise<any> {
  const ctrl = new AbortController()
  const t = setTimeout(() => ctrl.abort(), timeout)
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctrl.signal
    })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    return await r.json()
  } finally {
    clearTimeout(t)
  }
}

export async function callFreePool(prompt: string, system?: string): Promise<{ text: string; provider: string }> {
  const errors: string[] = []
  try {
    const d = await fetchJSON('https://text.pollinations.ai/openai', {
      model: 'openai',
      messages: msgs(prompt, system),
      temperature: 0.4
    })
    const text = d?.choices?.[0]?.message?.content
    if (text) return { text: String(text), provider: 'pollinations' }
    errors.push('pollinations: bad shape')
  } catch (e: any) { errors.push('pollinations: ' + (e?.message || 'network')) }
  for (const m of ['kilo-auto/free', 'upstage/solar-mini-4-5-free']) {
    try {
      const d = await fetchJSON('https://api.kilo.ai/api/gateway/chat/completions', {
        model: m,
        messages: msgs(prompt, system),
        temperature: 0.4
      })
      const text = d?.choices?.[0]?.message?.content
      if (text) return { text: String(text), provider: 'kilo' }
      errors.push('kilo/' + m + ': bad shape')
    } catch (e: any) {
      errors.push('kilo/' + m + ': ' + (e?.message || 'network'))
      break
    }
  }
  try {
    const d = await fetchJSON('https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions', {
      model: 'Meta-Llama-3_3-70B-Instruct',
      messages: msgs(prompt, system),
      temperature: 0.4
    })
    const text = d?.choices?.[0]?.message?.content
    if (text) return { text: String(text), provider: 'ovhcloud' }
    errors.push('ovhcloud: bad shape')
  } catch (e: any) { errors.push('ovhcloud: ' + (e?.message || 'network')) }
  throw new Error(errors.join('; '))
}