export function speakBengali(text: string) {
  try {
    if (!('speechSynthesis' in window)) return false
    const u = new SpeechSynthesisUtterance(text)
    u.lang = 'bn-BD'
    const voices = window.speechSynthesis.getVoices()
    const bn = voices.find(v => v.lang && v.lang.toLowerCase().startsWith('bn'))
    if (bn) u.voice = bn
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(u)
    return true
  } catch { return false }
}
export function hasSpeechSynthesis(): boolean { return typeof window !== 'undefined' && 'speechSynthesis' in window }