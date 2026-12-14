import axios from 'axios';

let apiOrigin = '';

export function isDesktopApp() {
  return Boolean(
    typeof window !== 'undefined' &&
      (window.__TAURI__?.core?.invoke || window.__TAURI_INTERNALS__?.invoke),
  );
}

export function apiUrl(path) {
  if (!path) return path;
  if (/^https?:\/\//i.test(path) || path.startsWith('blob:') || path.startsWith('data:')) {
    return path;
  }
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${apiOrigin}${normalized}`;
}

export async function initDesktopApi() {
  if (!isDesktopApp()) return '';
  const invoke = window.__TAURI__?.core?.invoke || window.__TAURI_INTERNALS__?.invoke;
  const backendUrl = await invoke('wait_for_backend');
  apiOrigin = String(backendUrl || '').replace(/\/+$/, '');
  api.defaults.baseURL = `${apiOrigin}/api`;
  return apiOrigin;
}

export async function downloadFromApi(path, filename) {
  const resp = await fetch(apiUrl(path));
  if (!resp.ok) {
    throw new Error(`Download failed (${resp.status})`);
  }
  const blob = await resp.blob();
  const objUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objUrl;
  link.download = filename || 'download';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
}

const api = axios.create({
  baseURL: '/api',
  timeout: 120000,
});

export async function uploadAttendancePdfs(files) {
  const formData = new FormData();
  for (const f of files) {
    formData.append('files', f);
  }
  const { data } = await api.post('/attendance/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function uploadMasterExcel(file) {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await api.post('/master-excel/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function listSavedMasterExcels() {
  const { data } = await api.get('/master-excel/list');
  return data;
}

export async function selectSavedMasterExcel(excelId) {
  const { data } = await api.get(`/master-excel/${excelId}`);
  return data;
}

export async function deleteSavedMasterExcel(excelId) {
  const { data } = await api.delete(`/master-excel/${excelId}`);
  return data;
}

export async function getMasterExcelWorkbookView(excelId) {
  const { data } = await api.get(`/master-excel/${excelId}/workbook-view`);
  return data;
}

export async function updateMasterExcelCell(excelId, payload) {
  const { data } = await api.patch(`/master-excel/${excelId}/cell`, payload);
  return data;
}

export async function updateMasterExcelColumnMapping(excelId, columnMapping) {
  const { data } = await api.patch(`/master-excel/${excelId}/column-mapping`, {
    column_mapping: columnMapping,
  });
  return data;
}

export async function getOcrModels() {
  const { data } = await api.get('/attendance/ocr-models');
  return data;
}

export async function getActivityLogs(hours = 8, level = '') {
  const { data } = await api.get('/attendance/logs', {
    params: { hours, ...(level ? { level } : {}) },
  });
  return data;
}

export async function startProcessing(payload) {
  const { data } = await api.post('/attendance/process', payload);
  return data;
}

export async function getProcessingStatus(jobId) {
  const { data } = await api.get(`/attendance/process/status/${jobId}`);
  return data;
}

export async function matchJsonRecords(payload) {
  const { data } = await api.post('/attendance/match-json', payload);
  return data;
}

const LOCAL_AGENT_URL = 'http://127.0.0.1:8765';

export async function checkLocalOcrAgent() {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1200);
    const resp = await fetch(`${LOCAL_AGENT_URL}/health`, { signal: controller.signal });
    clearTimeout(timer);
    if (!resp.ok) return null;
    return await resp.json();
  } catch {
    return null;
  }
}

export async function scanPdfsWithLocalAgent(files) {
  const formData = new FormData();
  for (const f of files) {
    formData.append('files', f);
  }
  const resp = await fetch(`${LOCAL_AGENT_URL}/scan`, {
    method: 'POST',
    body: formData,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `Local OCR Agent error (${resp.status})`);
  }
  return await resp.json();
}

/**
 * Subscribe to processing status via SSE (/process/stream/{jobId}),
 * automatically falling back to polling if EventSource is unavailable or blocked.
 */
export function subscribeProcessingStatus(jobId, { onUpdate, onError, onExpired }) {
  let active = true;
  let timer = null;
  let source = null;
  let receivedSseEvent = false;

  const startPolling = () => {
    const poll = async () => {
      if (!active) return;
      try {
        const res = await getProcessingStatus(jobId);
        if (!active) return;
        onUpdate(res);
        if (res.status === 'completed' || res.status === 'failed') return;
        timer = setTimeout(poll, 750);
      } catch (err) {
        if (!active) return;
        if (err?.response?.status === 404) {
          if (onExpired) onExpired();
          return;
        }
        timer = setTimeout(poll, 1500);
      }
    };
    poll();
  };

  if (typeof EventSource !== 'undefined') {
    source = new EventSource(apiUrl(`/api/attendance/process/stream/${jobId}`));
    source.onmessage = (event) => {
      if (!active) return;
      receivedSseEvent = true;
      try {
        const data = JSON.parse(event.data);
        onUpdate(data);
        if (data.status === 'completed' || data.status === 'failed') {
          source.close();
        }
      } catch {
        // Ignore malformed frame
      }
    };
    source.onerror = () => {
      if (!active) return;
      source.close();
      if (!receivedSseEvent) {
        // Proxy/network didn't allow SSE — transparently fall back to polling
        startPolling();
      } else if (onError) {
        onError('Lost connection to processing service.');
      }
    };
  } else {
    startPolling();
  }

  return () => {
    active = false;
    if (source) source.close();
    if (timer) clearTimeout(timer);
  };
}

export async function getJobResults(jobId) {
  const { data } = await api.get(`/attendance/results/${jobId}`);
  return data;
}

export async function getExcelEmployees(jobId, q = '', center = '') {
  const { data } = await api.get(`/attendance/excel-employees/${jobId}`, {
    params: { q, center },
  });
  return data;
}

export async function updateRecord(recordId, payload) {
  const { data } = await api.patch(`/attendance/records/${recordId}`, payload);
  return data;
}

export async function approveRecords(jobId, recordIds = null) {
  const { data } = await api.post(`/attendance/approve/${jobId}`, {
    record_ids: recordIds,
  });
  return data;
}

export async function generateUpdatedExcel(jobId, payload) {
  const { data } = await api.post(`/attendance/generate-excel/${jobId}`, payload);
  return data;
}

export async function getOcrJson(jobId) {
  const { data } = await api.get(`/attendance/ocr-json/${jobId}`);
  return data;
}

export async function commitOcrJsonToExcel(jobId, payload) {
  const { data } = await api.post(`/attendance/commit-json/${jobId}`, payload);
  return data;
}

// --- Isolated Mobile Document Scanner API ---

export async function createScanSession() {
  const { data } = await api.post('/scan/session');
  return data;
}

export async function detectDocumentCorners(file, sessionId = null) {
  const formData = new FormData();
  formData.append('file', file);
  if (sessionId) formData.append('session_id', sessionId);
  const { data } = await api.post('/scan/detect-corners', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function processScannedPage(payload) {
  const { data } = await api.post('/scan/process-page', payload);
  return data;
}

export async function generateScannedPdf(payload) {
  const { data } = await api.post('/scan/generate-pdf', payload);
  return data;
}
