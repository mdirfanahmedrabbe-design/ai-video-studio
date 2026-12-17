import { Routes, Route, Link } from 'react-router-dom'
import Studio from './pages/Studio'
import Keys from './pages/Keys'
import Skills from './pages/Skills'
import Media from './pages/Media'
import Integrations from './pages/Integrations'

export default function App() {
  return (
    <div className="app">
      <nav className="nav">
        <Link to="/">Studio</Link>
        <Link to="/keys">Keys</Link>
        <Link to="/skills">Skills</Link>
        <Link to="/media">Media</Link>
        <Link to="/integrations">Integrations</Link>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<Studio />} />
          <Route path="/keys" element={<Keys />} />
          <Route path="/skills" element={<Skills />} />
          <Route path="/media" element={<Media />} />
          <Route path="/integrations" element={<Integrations />} />
        </Routes>
      </main>
    </div>
  )
}
