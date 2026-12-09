import axios from 'axios';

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

export async function startProcessing(payload) {
  const { data } = await api.post('/attendance/process', payload);
  return data;
}

export async function getProcessingStatus(jobId) {
  const { data } = await api.get(`/attendance/process/status/${jobId}`);
  return data;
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
