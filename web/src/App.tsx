import { Routes, Route, Link } from 'react-router-dom'
import Studio from './pages/Studio'
import Keys from './pages/Keys'
import Skills from './pages/Skills'
import Media from './pages/Media'
import Integrations from './pages/Integrations'
import Overlays from './pages/Overlays'

export default function App() {
  return (
    <div className="app">
      <nav className="nav">
        <div style={{display:'flex',alignItems:'center',gap:8,marginRight:12}}>
          <img src="/ai-video-studio/presenter.jpg" alt="ছায়া" style={{width:24,height:32,objectFit:'cover',borderRadius:4}} />
          <span style={{fontWeight:'bold',color:'#fff'}}>ছায়া স্টুডিও</span>
        </div>
        <Link to="/">স্টুডিও</Link>
        <Link to="/keys">কী</Link>
        <Link to="/skills">স্কিল</Link>
        <Link to="/media">মিডিয়া</Link>
        <Link to="/overlays">ওভারলে</Link>
        <Link to="/integrations">ইন্টিগ্রেশন</Link>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<Studio />} />
          <Route path="/keys" element={<Keys />} />
          <Route path="/skills" element={<Skills />} />
          <Route path="/media" element={<Media />} />
          <Route path="/overlays" element={<Overlays />} />
          <Route path="/integrations" element={<Integrations />} />
        </Routes>
      </main>
    </div>
  )
}
