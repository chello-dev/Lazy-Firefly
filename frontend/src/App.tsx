import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import History from './pages/History'
import Import from './pages/Import'
import Review from './pages/Review'
import SettingsPage from './pages/Settings'
import Step from './pages/Step'

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Lazy Firefly</span>
        <nav>
          <NavLink to="/import">Import</NavLink>
          <NavLink to="/history">History</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/import" replace />} />
          <Route path="/import" element={<Import />} />
          <Route path="/batches/:id" element={<Review />} />
          <Route path="/batches/:id/step" element={<Step />} />
          <Route path="/history" element={<History />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
    </div>
  )
}
