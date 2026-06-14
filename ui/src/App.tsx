import React from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AppLayout } from './components/layout/AppLayout'
import { QueueView } from './pages/QueueView'
import { ConfigView } from './pages/ConfigView'
import { HistoryView } from './pages/HistoryView'
import { ReportDetailView } from './pages/ReportDetailView'

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<AppLayout />}>
          <Route index element={<QueueView />} />
          <Route path="config" element={<ConfigView />} />
          <Route path="history" element={<HistoryView />} />
          <Route path="history/:id" element={<ReportDetailView />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

export default App
