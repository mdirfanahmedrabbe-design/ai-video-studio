import { useState, useEffect } from 'react'

export default function useSkills() {
  const [skills, setSkills] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    (async () => {
      try {
        const [a, b] = await Promise.all([
          fetch('/ai-video-studio/skills/skills_a.json').then(r => r.json()),
          fetch('/ai-video-studio/skills/skills_b.json').then(r => r.json())
        ])
        setSkills([...a, ...b])
      } catch (e) { setSkills([]) }
      finally { setLoading(false) }
    })()
  }, [])
  return { skills, loading }
}
