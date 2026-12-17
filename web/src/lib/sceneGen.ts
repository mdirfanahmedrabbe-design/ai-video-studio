import { callFreePool } from './freePool'
import { callGemini } from './browserKeys'
import type { Scene } from './browserStudio'

export async function generateScenesAI(
  topic: string, minutes: number, aspect: string, instructions: string,
  geminiKey: string | null, consent: boolean
): Promise<Scene[]> {
  const count = Math.max(3, Math.round(minutes * 4))
  const system = 'You are a Bengali video scriptwriter. Return ONLY a valid JSON array of scene objects. Each object: {"title": string, "narration": string (in Bengali), "duration_ms": number, "visual_query": string}. No markdown, no extra text.'
  const prompt = `Topic: ${topic}\nLength: ${minutes} minutes\nAspect: ${aspect}\nInstructions: ${instructions || 'none'}\nGenerate exactly ${count} scenes. Narration in Bengali, 2-4 sentences each. Return JSON array only.`

  let text = ''
  if (geminiKey && consent) {
    text = await callGemini(prompt, geminiKey, 'gemini-2.0-flash')
  } else {
    const r = await callFreePool(prompt, system)
    text = r.text
  }

  let arr: any = null
  try {
    const cleaned = text.replace(/```json/gi, '').replace(/```/g, '').trim()
    const match = cleaned.match(/\[[\s\S]*\]/)
    arr = JSON.parse(match ? match[0] : cleaned)
  } catch {
    throw new Error('AI থেকে বৈধ JSON পাওয়া যায়নি।')
  }
  if (!Array.isArray(arr) || arr.length === 0) throw new Error('AI থেকে দৃশ্য পাওয়া যায়নি।')

  const per = Math.round((minutes * 60000) / arr.length)
  return arr.map((s: any, i: number) => ({
    scene_id: i + 1,
    title: String(s?.title || `${topic} — দৃশ্য ${i + 1}`),
    narration: String(s?.narration || ''),
    visual_query: String(s?.visual_query || `${topic} scene ${i + 1}`),
    duration_ms: Number(s?.duration_ms) || per
  }))
}