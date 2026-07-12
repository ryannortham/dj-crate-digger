import React from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AppLayout } from './components/layout/AppLayout'
import { QueueView } from './pages/QueueView'
import { ConfigView } from './pages/ConfigView'
import { ReviewedView } from './pages/ReviewedView'
import { DigView } from './pages/DigView'
import { TasteView } from './pages/TasteView'

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<AppLayout />}>
          <Route index element={<QueueView />} />
          <Route path="queue" element={<Navigate to="/" replace />} />
          <Route path="dig" element={<DigView />} />
          <Route path="reviewed" element={<ReviewedView />} />
          <Route path="taste" element={<TasteView />} />
          <Route path="rankings" element={<Navigate to="/taste" replace />} />
          <Route path="config" element={<ConfigView />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

export default App
