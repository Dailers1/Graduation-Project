const API_BASE = ''

export async function getHealth() {
  const res = await fetch(`${API_BASE}/api/health`)
  return res.json()
}

export async function createMockSession(payload) {
  const res = await fetch(`${API_BASE}/api/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function uploadVideoSession(formData) {
  const res = await fetch(`${API_BASE}/api/sessions/upload`, {
    method: 'POST',
    body: formData,
  })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function updateSessionConfig(sessionId, config) {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}/config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config),
  })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function stopSession(sessionId) {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}/stop`, {
    method: 'POST',
  })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function listSessions() {
  const res = await fetch(`${API_BASE}/api/sessions`)
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function deleteSession(sessionId) {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`, {
    method: 'DELETE',
  })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function testRemoteApi(apiUrl, apiKey = '') {
  const res = await fetch(`${API_BASE}/api/detector/test-remote`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ api_url: apiUrl, api_key: apiKey }),
  })
  return res.json()
}

export function getExportCsvUrl(sessionId) {
  return `${API_BASE}/api/sessions/${sessionId}/export`
}

export function createStreamSocket(sessionId) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return new WebSocket(`${protocol}//${window.location.host}/ws/stream/${sessionId}`)
}
