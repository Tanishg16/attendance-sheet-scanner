import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, ChevronDown, Cpu, Database, Download, FileSpreadsheet, FolderOpen, Maximize2, Minimize2, PictureInPicture2, Play, RefreshCw, AlertCircle, Sparkles, Trash2, Upload, X } from 'lucide-react';
import {
  apiUrl,
  checkLocalOcrAgent,
  deleteSavedMasterExcel,
  downloadFromApi,
  getOcrModels,
  isDesktopApp,
  listSavedMasterExcels,
  matchJsonRecords,
  scanPdfsWithLocalAgent,
  selectSavedMasterExcel,
  startProcessing,
  subscribeProcessingStatus,
  uploadAttendancePdfs,
  uploadMasterExcel,
  updateMasterExcelCell,
  updateMasterExcelColumnMapping,
} from '../services/api';
import ScannedPdfViewer from '../components/ScannedPdfViewer';
import ExcelSheetViewer from '../components/ExcelSheetViewer';
import Verification from './Verification';

const DEFAULT_OCR_MODELS = [
  {
    id: 'paddle',
    label: 'PaddleOCR (English ONNX)',
    provider: 'Local',
    configured: true,
    description: 'Local CPU English-only ONNX OCR — faster & lightweight',
  },
  {
    id: 'veryfi',
    label: 'Veryfi OCR',
    provider: 'Cloud API',
    configured: false,
    description: 'Full-page Veryfi OCR API (requires VERYFI_* keys)',
  },
  {
    id: 'gemini',
    label: 'Gemini OCR',
    provider: 'Cloud API',
    configured: false,
    description: 'Full-page Gemini Vision OCR (requires GEMINI_API_KEY)',
  },
];

function colLetterToNumber(val) {
  if (typeof val === 'number' && Number.isInteger(val) && val >= 1) return val;
  if (typeof val === 'string') {
    const trimmed = val.trim().toUpperCase();
    if (/^\d+$/.test(trimmed)) return Number(trimmed);
    if (/^[A-Z]+$/.test(trimmed)) {
      let num = 0;
      for (let i = 0; i < trimmed.length; i += 1) {
        num = num * 26 + (trimmed.charCodeAt(i) - 64);
      }
      return num;
    }
  }
  return undefined;
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail;
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (typeof d === 'string' ? d : d?.msg || JSON.stringify(d))).join('; ');
  }
  if (typeof detail === 'object') return detail.msg || JSON.stringify(detail);
  return String(detail);
}

export default function ScannerWorkspace({ dark = true, viewMode = 'split', onViewModeChange }) {
  // Excel state (Left panel)
  const [savedExcels, setSavedExcels] = useState([]);
  const [excelData, setExcelData] = useState(null);
  const [excelLoading, setExcelLoading] = useState(false);
  const [excelError, setExcelError] = useState('');
  const [updatedOnly, setUpdatedOnly] = useState(false);
  const [markValue, setMarkValue] = useState('P');
  const [targetDateCol, setTargetDateCol] = useState('');
  const [showColMapper, setShowColMapper] = useState(false);
  const [colDraft, setColDraft] = useState({});
  const [savingColMap, setSavingColMap] = useState(false);
  const [excelExpanded, setExcelExpanded] = useState(false);
  const [pipMinimized, setPipMinimized] = useState(false);
  const [pipLarge, setPipLarge] = useState(false);
  const [pipHidden, setPipHidden] = useState(false);
  const [localAgentInfo, setLocalAgentInfo] = useState(null);

  useEffect(() => {
    if (excelData?.column_mapping) {
      const normalized = {};
      for (const [k, v] of Object.entries(excelData.column_mapping)) {
        const num = colLetterToNumber(v);
        if (num) normalized[k] = num;
      }
      setColDraft(normalized);
      if (
        !excelData.column_mapping.employee_name ||
        !excelData.column_mapping.contact_number ||
        excelData.employee_count === 0
      ) {
        setShowColMapper(true);
      }
    }
  }, [excelData?.excel_id, excelData?.column_mapping, excelData?.employee_count]);

  const refreshSavedExcels = async () => {
    try {
      const res = await listSavedMasterExcels();
      setSavedExcels(res.workbooks || []);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    refreshSavedExcels();
    getOcrModels()
      .then((res) => {
        if (Array.isArray(res?.models) && res.models.length) {
          setOcrModels(res.models);
        }
      })
      .catch(() => {
        // keep default models list if offline
      });
    if (!isDesktopApp()) {
      checkLocalOcrAgent().then((info) => {
        if (info?.status === 'ok') setLocalAgentInfo(info);
      });
    }
  }, []);

  useEffect(() => {
    const handleOutsideClick = (e) => {
      if (modelMenuRef.current && !modelMenuRef.current.contains(e.target)) {
        setModelMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  // PDF state (Right panel)
  const [pdfFiles, setPdfFiles] = useState([]);
  const [pdfUploadData, setPdfUploadData] = useState(null);
  const [activePdfIndex, setActivePdfIndex] = useState(0);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState('');

  // OCR Model selection state
  const [ocrModels, setOcrModels] = useState(DEFAULT_OCR_MODELS);
  const [selectedOcrModel, setSelectedOcrModel] = useState('paddle');
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const modelMenuRef = useRef(null);

  // Processing state
  const [jobId, setJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);
  const [jobResults, setJobResults] = useState(null);
  const [latestExport, setLatestExport] = useState(null);

  const handleExcelSelect = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setExcelError('');
    setExcelLoading(true);
    try {
      const res = await uploadMasterExcel(file);
      setExcelData(res);
      await refreshSavedExcels();
    } catch (err) {
      setExcelError(err.response?.data?.detail || 'Failed to read Master Excel.');
    } finally {
      setExcelLoading(false);
    }
  };

  const handleSavedExcelPick = async (excelId) => {
    if (!excelId) return;
    setExcelError('');
    setExcelLoading(true);
    try {
      const res = await selectSavedMasterExcel(excelId);
      setExcelData(res);
    } catch (err) {
      setExcelError(err.response?.data?.detail || 'Failed to load saved Excel from DB.');
    } finally {
      setExcelLoading(false);
    }
  };

  const handleDeleteSavedExcel = async () => {
    if (!excelData?.excel_id) return;
    setExcelError('');
    setExcelLoading(true);
    try {
      await deleteSavedMasterExcel(excelData.excel_id);
      setExcelData(null);
      setLatestExport(null);
      setTargetDateCol('');
      await refreshSavedExcels();
    } catch (err) {
      setExcelError(err.response?.data?.detail || 'Failed to remove saved Excel.');
    } finally {
      setExcelLoading(false);
    }
  };

  const handlePdfSelect = async (e) => {
    const allFiles = Array.from(e.target.files || []);
    e.target.value = '';
    const files = allFiles
      .filter((f) => f.name.toLowerCase().endsWith('.pdf'))
      .sort((a, b) =>
        (a.webkitRelativePath || a.name).localeCompare(b.webkitRelativePath || b.name, undefined, {
          numeric: true,
          sensitivity: 'base',
        }),
      );
    if (!files.length) {
      if (allFiles.length) setPdfError('No .pdf files found in the selected folder.');
      return;
    }
    setPdfError('');
    setPdfLoading(true);
    setPdfFiles(files);
    setActivePdfIndex(0);
    setJobId(null);
    setJobStatus(null);
    setJobResults(null);
    try {
      const res = await uploadAttendancePdfs(files);
      setPdfUploadData(res);
    } catch (err) {
      setPdfUploadData(null);
      setPdfError(err.response?.data?.detail || 'Failed to upload PDF(s).');
    } finally {
      setPdfLoading(false);
    }
  };

  const handleStartProcess = async () => {
    if (!pdfUploadData || !excelData) return;
    setPdfError('');

    // Hybrid Mode: if Local OCR Agent (127.0.0.1:8765) is running and Paddle is selected,
    // run heavy OCR on the user's PC and send only the extracted JSON to the central server.
    if (!isDesktopApp() && selectedOcrModel === 'paddle' && localAgentInfo && pdfFiles.length > 0) {
      try {
        setJobId(null);
        setJobResults(null);
        setJobStatus({
          job_id: 'local_scanning',
          status: 'processing',
          stage: 'Scanning locally on your PC',
          stage_index: 5,
          total_stages: 11,
          progress_percent: 30,
          message: `Scanning ${pdfFiles.length} PDF(s) via Local OCR Agent (${localAgentInfo.model})...`,
          current_page: 1,
          total_pages: Math.max(1, runningPageOffset),
        });

        const scanned = await scanPdfsWithLocalAgent(pdfFiles);
        setJobStatus((prev) =>
          prev
            ? {
                ...prev,
                progress_percent: 85,
                stage_index: 9,
                message: `Matching ${scanned.records?.length || 0} extracted rows with central Excel...`,
              }
            : null,
        );

        const matchedRes = await matchJsonRecords({
          excel_id: excelData.excel_id,
          batch_id: pdfUploadData.batch_id || 'client_json',
          target_date_column: targetDateCol || null,
          attendance_mark_value: markValue,
          extracted_headers: scanned.extracted_headers || [],
          records: scanned.records || [],
        });
        setJobId(matchedRes.job_id);
        setJobStatus(matchedRes);
        return;
      } catch (err) {
        // If local agent stopped mid-way, fall back transparently to server OCR
        setLocalAgentInfo(null);
        setPdfError('');
      }
    }

    try {
      const res = await startProcessing({
        batch_id: pdfUploadData.batch_id,
        excel_id: excelData.excel_id,
        target_date_column: targetDateCol || null,
        attendance_mark_value: markValue,
        ocr_model: selectedOcrModel,
      });
      setJobId(res.job_id);
      setJobStatus(res);
      setJobResults(null);
    } catch (err) {
      setPdfError(formatApiError(err, 'Could not start processing.'));
    }
  };

  useEffect(() => {
    if (!jobId) return;
    return subscribeProcessingStatus(jobId, {
      onUpdate: (res) => {
        setJobStatus(res);
        if (res.status === 'failed') {
          setPdfError(res.error || res.message || 'Processing failed.');
        }
      },
      onExpired: () => {
        setPdfError('Processing job expired or server restarted. Please scan again.');
        setJobStatus((prev) => (prev ? { ...prev, status: 'failed' } : null));
      },
      onError: (msg) => {
        setPdfError(msg);
      },
    });
  }, [jobId]);

  const isScanning = Boolean(jobStatus && jobStatus.status !== 'completed' && jobStatus.status !== 'failed');
  const isCompleted = jobStatus?.status === 'completed';

  const uploadedFiles = pdfUploadData?.files || [];
  let runningPageOffset = 0;
  const pdfFileRanges = uploadedFiles.map((f) => {
    const startPage = runningPageOffset + 1;
    const endPage = runningPageOffset + (f.page_count || 1);
    const offset = runningPageOffset;
    runningPageOffset = endPage;
    return { startPage, endPage, offset };
  });
  const currentScanPage = jobStatus?.current_page || 1;
  const scanningFileIndex = Math.max(
    0,
    pdfFileRanges.findIndex((r) => currentScanPage >= r.startPage && currentScanPage <= r.endPage),
  );
  const effectivePdfIndex = isScanning ? scanningFileIndex : Math.min(activePdfIndex, Math.max(0, uploadedFiles.length - 1));
  const activePageOffset = pdfFileRanges[effectivePdfIndex]?.offset || 0;

  const panelCls = dark
    ? 'border-slate-800 bg-[#141e30] text-slate-100'
    : 'border-slate-200 bg-white text-slate-900';
  const dropCls = dark
    ? 'border-slate-700 bg-slate-900/60 hover:border-cyan-500/60'
    : 'border-slate-300 bg-slate-50 hover:border-indigo-400';
  const subText = dark ? 'text-slate-400' : 'text-slate-500';

  const matchedRowSet = new Set(
    (jobResults?.records || []).map((r) => r.matched_excel_row).filter(Boolean),
  );
  const previewRows = (excelData?.preview_rows || []).filter(
    (row) => !updatedOnly || !isCompleted || matchedRowSet.has(row.row_number),
  );

  return (
    <div className="space-y-6">
      {/* Green Completion Banner (matches Screenshot 3) */}
      {isCompleted && jobResults && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-4 py-2.5 text-xs font-medium text-emerald-300">
          Scanned {jobResults.records?.length || 0} staff rows from{' '}
          {pdfUploadData?.files?.reduce((a, b) => a + b.page_count, 0) || 1} page(s) using PaddleOCR. Review below and export.
        </div>
      )}

      {/* Side-by-Side Split / Full-Screen Panels */}
      <div className={`grid gap-4 ${viewMode === 'split' ? 'lg:grid-cols-2' : 'grid-cols-1'}`}>
        {/* LEFT PANEL: 1. Master Attendance Excel (Left) */}
        {viewMode !== 'scanner' && (
        <div className={`flex flex-col justify-between rounded-xl border p-4 shadow-sm ${panelCls}`}>
          <div>
            <div className="mb-4 flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">1. Master Attendance Excel (Left)</h2>
              {excelData ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {excelData.employee_count} staff, {excelData.date_columns.length} date cols
                </span>
              ) : (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    dark ? 'border-slate-700 bg-slate-800 text-slate-400' : 'border-slate-200 bg-slate-100 text-slate-500'
                  }`}
                >
                  Not Loaded
                </span>
              )}
            </div>

            {savedExcels.length > 0 && (
              <div className="mb-3 flex items-center gap-2">
                <Database className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                <select
                  value={excelData?.excel_id || ''}
                  onChange={(e) => handleSavedExcelPick(e.target.value)}
                  className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${
                    dark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-300 bg-white'
                  }`}
                >
                  <option value="">-- Select Saved Master Excel from DB ({savedExcels.length}) --</option>
                  {savedExcels.map((w) => (
                    <option key={w.excel_id} value={w.excel_id}>
                      {w.filename} ({w.employee_count} staff, {w.date_count} dates)
                    </option>
                  ))}
                </select>
                {excelData?.excel_id && (
                  <button
                    type="button"
                    onClick={handleDeleteSavedExcel}
                    disabled={excelLoading}
                    title="Remove selected Master Excel from DB"
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1.5 text-xs font-medium text-rose-300 transition hover:bg-rose-500/25 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Remove
                  </button>
                )}
              </div>
            )}

            {!excelData ? (
              <label
                className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-4 py-10 text-center transition ${dropCls}`}
              >
                <span className="text-sm font-medium">
                  {excelLoading
                    ? 'Validating Master Excel...'
                    : 'Drag & drop your Master Attendance Excel (.xlsx / .xlsm)'}
                </span>
                <span className={`mt-1 text-xs ${subText}`}>
                  Keeps all other dates &amp; centres untouched — only marks the scanned date &amp; centre
                </span>
                <input type="file" accept=".xlsx,.xlsm" onChange={handleExcelSelect} className="hidden" />
              </label>
            ) : (
              <div>
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2 font-medium">
                    <FileSpreadsheet className="h-4 w-4 text-emerald-400" />
                    <span className="truncate max-w-[220px]">
                      {excelData.filename} ({excelData.primary_sheet})
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className={`flex items-center gap-1.5 ${subText}`}>
                      <input
                        type="checkbox"
                        checked={updatedOnly}
                        onChange={(e) => setUpdatedOnly(e.target.checked)}
                      />
                      Updated Only
                    </label>
                    <a
                      href={apiUrl(latestExport?.download_url || `/api/master-excel/${excelData.excel_id}/download`)}
                      download={latestExport?.filename || excelData.filename}
                      onClick={(e) => {
                        e.preventDefault();
                        downloadFromApi(
                          latestExport?.download_url || `/api/master-excel/${excelData.excel_id}/download`,
                          latestExport?.filename || excelData.filename,
                        ).catch((err) => setExcelError(err?.message || 'Download failed.'));
                      }}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                    >
                      <Download className="h-3 w-3" />
                      Download Excel
                    </a>
                    <button
                      type="button"
                      onClick={() => setShowColMapper((v) => !v)}
                      className={`rounded border px-2 py-1 text-[11px] font-medium ${
                        !excelData.column_mapping?.employee_name
                          ? 'border-amber-500/70 bg-amber-500/15 text-amber-300'
                          : dark
                          ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700'
                          : 'border-slate-300 bg-slate-100 text-slate-700'
                      }`}
                      title="Declare which Excel columns hold Name, Contact, Aadhaar, Center, State, City"
                    >
                      {showColMapper ? 'Hide Columns' : 'Map Columns'}
                    </button>
                    <label
                      className={`cursor-pointer rounded border px-2 py-1 text-[11px] font-medium ${
                        dark ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700' : 'border-slate-300 bg-slate-100'
                      }`}
                    >
                      Change Excel
                      <input type="file" accept=".xlsx,.xlsm" onChange={handleExcelSelect} className="hidden" />
                    </label>
                  </div>
                </div>

                {(() => {
                  const cm = excelData.column_mapping || {};
                  const missingLabels = [
                    !cm.employee_name && 'Staff Name',
                    !cm.contact_number && 'Contact / Mobile',
                    !cm.aadhaar_number && 'Aadhaar Number',
                    !cm.center_name && 'Center Name',
                  ].filter(Boolean);
                  if (missingLabels.length === 0 && excelData.employee_count > 0) return null;
                  return (
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-2 text-[11px] text-amber-200">
                      <span>
                        <strong className="font-semibold">Column Mapping Needed:</strong>{' '}
                        {excelData.employee_count === 0
                          ? 'No staff rows detected automatically.'
                          : `Could not auto-detect ${missingLabels.join(', ')}.`}{' '}
                        Please select the correct columns and click <strong>Apply Mapping</strong>.
                      </span>
                      {!showColMapper && (
                        <button
                          type="button"
                          onClick={() => setShowColMapper(true)}
                          className="rounded bg-amber-500 px-2 py-0.5 text-[10px] font-semibold text-slate-950 hover:bg-amber-400"
                        >
                          Map Columns Now
                        </button>
                      )}
                    </div>
                  );
                })()}

                {showColMapper && Array.isArray(excelData.preview_headers) && excelData.preview_headers.length > 0 && (
                  <div
                    className={`mb-2 rounded-lg border p-2.5 text-[11px] ${
                      dark ? 'border-slate-700 bg-slate-900/90 text-slate-200' : 'border-slate-300 bg-slate-50 text-slate-800'
                    }`}
                  >
                    <div className="mb-2 flex items-center justify-between">
                      <span className="font-semibold">
                        Declare Excel Columns (Auto-detected, override if needed)
                      </span>
                      <button
                        type="button"
                        disabled={savingColMap}
                        onClick={async () => {
                          if (!excelData?.excel_id) return;
                          setSavingColMap(true);
                          setExcelError('');
                          try {
                            const cleanDraft = Object.fromEntries(
                              Object.entries(colDraft || {}).filter(
                                ([, v]) => Number.isInteger(Number(v)) && Number(v) >= 1,
                              ).map(([k, v]) => [k, Number(v)]),
                            );
                            const updated = await updateMasterExcelColumnMapping(excelData.excel_id, cleanDraft);
                            setExcelData(updated);
                            setShowColMapper(false);
                          } catch (err) {
                            setExcelError(formatApiError(err, 'Failed to update column mapping.'));
                          } finally {
                            setSavingColMap(false);
                          }
                        }}
                        className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                      >
                        {savingColMap ? 'Applying...' : 'Apply Mapping'}
                      </button>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                      {[
                        { key: 'employee_name', label: 'Staff Name *' },
                        { key: 'contact_number', label: 'Contact / Mobile' },
                        { key: 'aadhaar_number', label: 'Aadhaar Number' },
                        { key: 'center_name', label: 'Center Name' },
                        { key: 'state', label: 'State' },
                        { key: 'city', label: 'City' },
                      ].map(({ key, label }) => (
                        <label key={key} className="flex flex-col gap-1">
                          <span className={subText}>{label}</span>
                          <select
                            value={colDraft[key] || ''}
                            onChange={(e) => {
                              const val = e.target.value ? Number(e.target.value) : undefined;
                              setColDraft((prev) => {
                                const next = { ...prev };
                                if (val) next[key] = val;
                                else delete next[key];
                                return next;
                              });
                            }}
                            className={`rounded border px-1.5 py-1 text-[11px] ${
                              dark ? 'border-slate-700 bg-slate-800 text-slate-100' : 'border-slate-300 bg-white text-slate-900'
                            }`}
                          >
                            <option value="">-- Auto / None --</option>
                            {excelData.preview_headers.map((hdr, idx) => {
                              const colNum = idx + 1;
                              const colLetter = String.fromCharCode(65 + (idx % 26));
                              const prefix = idx >= 26 ? String.fromCharCode(64 + Math.floor(idx / 26)) + colLetter : colLetter;
                              return (
                                <option key={colNum} value={colNum}>
                                  {prefix}: {hdr || `Column ${colNum}`}
                                </option>
                              );
                            })}
                          </select>
                        </label>
                      ))}
                    </div>
                  </div>
                )}

                {/* Authentic Excel Sheet Viewer */}
                <ExcelSheetViewer
                  excelData={excelData}
                  matchedRowSet={matchedRowSet}
                  updatedOnly={updatedOnly}
                  isCompleted={isCompleted}
                  refreshTrigger={latestExport?.filename || jobStatus?.status || ''}
                  onExpandedChange={setExcelExpanded}
                  onCellUpdate={async (rowNumber, colIndex, nextVal, sheetName) => {
                    if (!excelData?.excel_id) return;
                    const updated = await updateMasterExcelCell(excelData.excel_id, {
                      row_number: rowNumber,
                      col_index: colIndex,
                      value: nextVal,
                      sheet_name: sheetName,
                    });
                    setExcelData(updated);
                  }}
                />
              </div>
            )}

            {excelError && (
              <div className="mt-3 flex items-center gap-2 rounded-lg bg-rose-500/15 p-2.5 text-xs text-rose-300">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{excelError}</span>
              </div>
            )}
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-4 border-t border-slate-800/60 pt-3 text-xs">
            <div className="flex items-center gap-2">
              <span className={subText}>Mark Present As:</span>
              <select
                value={markValue}
                onChange={(e) => setMarkValue(e.target.value)}
                className={`rounded border px-2 py-1 ${
                  dark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-300 bg-white'
                }`}
              >
                <option value="P">P</option>
                <option value="Present">Present</option>
              </select>
            </div>
            <div className="flex items-center gap-2">
              <span className={subText}>Target Date Column:</span>
              <select
                value={targetDateCol}
                onChange={(e) => setTargetDateCol(e.target.value)}
                className={`rounded border px-2 py-1 ${
                  dark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-300 bg-white'
                }`}
              >
                <option value="">Auto-detect from PDF</option>
                {(excelData?.date_columns || []).map((dc) => (
                  <option key={dc} value={dc}>
                    {dc}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
        )}

        {/* RIGHT PANEL: 2. Filled Attendance PDF / Photo (Right) */}
        {viewMode !== 'excel' && (
        <div className={`flex flex-col justify-between rounded-xl border p-4 shadow-sm ${panelCls}`}>
          <div>
            <div className="mb-4 flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">2. Filled Attendance PDF / Photo (Right)</h2>
              <div className="relative" ref={modelMenuRef}>
                {(() => {
                  const activeModel = ocrModels.find((m) => m.id === selectedOcrModel) || ocrModels[0];
                  return (
                    <>
                      <button
                        type="button"
                        disabled={isScanning}
                        onClick={() => setModelMenuOpen((prev) => !prev)}
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                          activeModel.configured
                            ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400 hover:bg-emerald-500/25'
                            : 'border-amber-500/40 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25'
                        } disabled:cursor-not-allowed disabled:opacity-50`}
                        title="Select OCR Model"
                      >
                        <span
                          className={`h-2 w-2 rounded-full ${
                            activeModel.configured ? 'bg-emerald-400' : 'bg-amber-400'
                          }`}
                        />
                        {activeModel.id === 'paddle' ? (
                          <Cpu className="h-3 w-3" />
                        ) : (
                          <Sparkles className="h-3 w-3" />
                        )}
                        <span>{activeModel.label}</span>
                        <ChevronDown className="h-3 w-3 opacity-80" />
                      </button>

                      {modelMenuOpen && (
                        <div
                          className={`absolute right-0 z-30 mt-1.5 w-72 rounded-xl border p-1.5 shadow-xl ${
                            dark
                              ? 'border-slate-700 bg-slate-900 text-slate-100'
                              : 'border-slate-200 bg-white text-slate-900'
                          }`}
                        >
                          <div className={`px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider ${subText}`}>
                            Select OCR Model
                          </div>
                          {ocrModels.map((m) => {
                            const isSelected = m.id === selectedOcrModel;
                            return (
                              <button
                                key={m.id}
                                type="button"
                                onClick={() => {
                                  setSelectedOcrModel(m.id);
                                  setModelMenuOpen(false);
                                }}
                                className={`flex w-full items-start justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                                  isSelected
                                    ? dark
                                      ? 'bg-indigo-500/20 text-indigo-200'
                                      : 'bg-indigo-50 text-indigo-700'
                                    : dark
                                      ? 'hover:bg-slate-800'
                                      : 'hover:bg-slate-100'
                                }`}
                              >
                                <div className="min-w-0">
                                  <div className="flex items-center gap-1.5 font-medium">
                                    <span
                                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                                        m.configured ? 'bg-emerald-400' : 'bg-amber-400'
                                      }`}
                                    />
                                    <span className="truncate">{m.label}</span>
                                  </div>
                                  <div className={`mt-0.5 text-[10px] ${subText}`}>
                                    {m.description}
                                  </div>
                                </div>
                                <span
                                  className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                                    m.configured
                                      ? 'bg-emerald-500/15 text-emerald-400'
                                      : 'bg-amber-500/15 text-amber-400'
                                  }`}
                                >
                                  {m.configured ? m.provider : 'Key Missing'}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>

            {!pdfUploadData ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <label
                  className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-4 py-8 text-center transition ${dropCls}`}
                >
                  <Upload className="mb-2 h-6 w-6 text-cyan-400" />
                  <span className="text-xs font-semibold">
                    {pdfLoading ? 'Uploading PDF(s)...' : 'Upload PDF File(s)'}
                  </span>
                  <span className={`mt-1 text-[11px] ${subText}`}>
                    Single or multiple center PDFs
                  </span>
                  <input type="file" accept=".pdf,application/pdf" multiple onChange={handlePdfSelect} className="hidden" />
                </label>

                <label
                  className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-4 py-8 text-center transition ${dropCls}`}
                >
                  <FolderOpen className="mb-2 h-6 w-6 text-emerald-400" />
                  <span className="text-xs font-semibold">
                    {pdfLoading ? 'Scanning Folder...' : 'Upload Folder (Multi-Center)'}
                  </span>
                  <span className={`mt-1 text-[11px] ${subText}`}>
                    Select a folder with multiple center PDFs
                  </span>
                  <input
                    type="file"
                    webkitdirectory=""
                    directory=""
                    multiple
                    onChange={handlePdfSelect}
                    className="hidden"
                  />
                </label>
              </div>
            ) : (
              <div className="space-y-3">
                <div className={`rounded-lg border p-3 text-xs ${dark ? 'border-slate-700 bg-slate-900/80' : 'border-slate-200 bg-slate-50'}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-medium">
                    <span>
                      Uploaded: {uploadedFiles.length} PDF(s) ({runningPageOffset} pages total)
                    </span>
                    <div className="flex items-center gap-3">
                      <label className="cursor-pointer text-cyan-400 hover:underline">
                        Change PDF
                        <input type="file" accept=".pdf,application/pdf" multiple onChange={handlePdfSelect} className="hidden" />
                      </label>
                      <label className="cursor-pointer text-emerald-400 hover:underline">
                        Change Folder
                        <input
                          type="file"
                          webkitdirectory=""
                          directory=""
                          multiple
                          onChange={handlePdfSelect}
                          className="hidden"
                        />
                      </label>
                    </div>
                  </div>

                  {uploadedFiles.length > 0 && (
                    <div className="mt-2.5 max-h-36 space-y-1 overflow-y-auto pr-1">
                      {uploadedFiles.map((f, idx) => {
                        const range = pdfFileRanges[idx];
                        const isSelected = idx === effectivePdfIndex;
                        const fileDone = isCompleted || (isScanning && currentScanPage > range.endPage);
                        const fileScanning = isScanning && currentScanPage >= range.startPage && currentScanPage <= range.endPage;
                        return (
                          <button
                            key={f.file_id || `${f.filename}-${idx}`}
                            type="button"
                            onClick={() => !isScanning && setActivePdfIndex(idx)}
                            className={`flex w-full items-center justify-between rounded border px-2.5 py-1.5 text-left text-[11px] transition ${
                              isSelected
                                ? dark
                                  ? 'border-cyan-500/60 bg-cyan-500/10 text-cyan-200'
                                  : 'border-indigo-400 bg-indigo-50 text-indigo-900'
                                : dark
                                ? 'border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700'
                                : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300'
                            }`}
                          >
                            <span className="truncate pr-2">
                              {idx + 1}. {f.filename} ({f.page_count}p)
                            </span>
                            {jobId && (
                              <span
                                className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                  fileDone
                                    ? 'bg-emerald-500/20 text-emerald-300'
                                    : fileScanning
                                    ? 'bg-cyan-500/20 text-cyan-300'
                                    : 'bg-slate-700/60 text-slate-400'
                                }`}
                              >
                                {fileDone ? 'Done' : fileScanning ? 'Scanning...' : 'Queued'}
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <ScannedPdfViewer
                  files={pdfFiles}
                  activeFileIndex={effectivePdfIndex}
                  activeFilePageOffset={activePageOffset}
                  currentPage={jobStatus?.current_page || 1}
                  totalPages={jobStatus?.total_pages || 1}
                  isScanning={isScanning}
                  progressPercent={jobStatus?.progress_percent || 0}
                  statusMessage={jobStatus?.message || ''}
                  records={jobResults?.records || []}
                  dark={dark}
                />
              </div>
            )}

            {pdfError && (
              <div className="mt-3 flex items-center gap-2 rounded-lg bg-rose-500/15 p-2.5 text-xs text-rose-300">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{pdfError}</span>
              </div>
            )}
          </div>

          <div className="mt-4 flex items-center justify-between border-t border-slate-800/60 pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-xs ${subText}`}>
                {(ocrModels.find((m) => m.id === selectedOcrModel) || ocrModels[0]).description}
              </span>
              {selectedOcrModel === 'paddle' && localAgentInfo && (
                <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-400">
                  Local Agent: ON
                </span>
              )}
            </div>
            <button
              type="button"
              disabled={!excelData || !pdfUploadData || isScanning}
              onClick={handleStartProcess}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {isScanning ? (
                <>
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  Scanning...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  Process Attendance
                </>
              )}
            </button>
          </div>
        </div>
        )}
      </div>

      {/* Verification & Excel Download Table */}
      {isCompleted && jobId && (
        <Verification
          jobId={jobId}
          dark={dark}
          targetDateColProp={targetDateCol}
          markValueProp={markValue}
          onResultsLoaded={setJobResults}
          onExcelUpdated={async (exportRes) => {
            setLatestExport(exportRes);
            if (excelData?.excel_id) {
              try {
                const refreshed = await selectSavedMasterExcel(excelData.excel_id);
                setExcelData(refreshed);
                await refreshSavedExcels();
              } catch {
                // ignore
              }
            }
          }}
        />
      )}

      {/* Picture-in-Picture (PiP) Scanner Overlay when Excel is Full Sheet or Full Excel mode */}
      {(excelExpanded || viewMode === 'excel') && pdfFiles.length > 0 && (
        pipHidden ? (
          <button
            type="button"
            onClick={() => {
              setPipHidden(false);
              setPipMinimized(false);
            }}
            className="fixed bottom-4 right-4 z-[60] inline-flex items-center gap-2 rounded-full border border-cyan-500/50 bg-[#0f172a]/95 px-3.5 py-2 text-xs font-semibold text-cyan-300 shadow-2xl backdrop-blur-md hover:bg-slate-800"
          >
            <PictureInPicture2 className="h-4 w-4" />
            Show Scanner PiP {isScanning ? `(${jobStatus?.progress_percent || 0}%)` : ''}
          </button>
        ) : (
          <div
            className={`fixed bottom-4 right-4 z-[60] flex flex-col overflow-hidden rounded-xl border shadow-2xl backdrop-blur-md transition-all ${
              pipMinimized
                ? 'w-72'
                : pipLarge
                ? 'w-[540px] max-w-[92vw]'
                : 'w-[370px] max-w-[90vw]'
            } ${dark ? 'border-slate-700 bg-[#0f172a]/95 text-slate-100' : 'border-slate-300 bg-white/95 text-slate-900'}`}
          >
            <div
              className={`flex items-center justify-between gap-2 border-b px-3 py-2 text-xs ${
                dark ? 'border-slate-800 bg-slate-900/90' : 'border-slate-200 bg-slate-100'
              }`}
            >
              <div className="flex min-w-0 items-center gap-1.5 font-semibold">
                <PictureInPicture2 className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                <span className="truncate">
                  Scanner PiP {isScanning ? `• ${jobStatus?.progress_percent || 0}%` : isCompleted ? `• ${jobResults?.records?.length || 0} scanned` : ''}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {!pipMinimized && (
                  <button
                    type="button"
                    onClick={() => setPipLarge((v) => !v)}
                    title={pipLarge ? 'Compact size' : 'Larger PiP'}
                    className="rounded p-1 hover:bg-slate-700/50"
                  >
                    {pipLarge ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setPipMinimized((v) => !v)}
                  title={pipMinimized ? 'Expand PiP' : 'Minimize PiP'}
                  className="rounded px-1.5 py-0.5 text-[11px] font-bold hover:bg-slate-700/50"
                >
                  {pipMinimized ? '▲' : '▼'}
                </button>
                <button
                  type="button"
                  onClick={() => setPipHidden(true)}
                  title="Hide PiP"
                  className="rounded p-1 hover:bg-rose-500/20 hover:text-rose-400"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {!pipMinimized && (
              <div className={`overflow-y-auto p-2.5 ${pipLarge ? 'max-h-[70vh]' : 'max-h-[48vh]'}`}>
                <ScannedPdfViewer
                  files={pdfFiles}
                  activeFileIndex={effectivePdfIndex}
                  activeFilePageOffset={activePageOffset}
                  currentPage={jobStatus?.current_page || 1}
                  totalPages={jobStatus?.total_pages || 1}
                  isScanning={isScanning}
                  progressPercent={jobStatus?.progress_percent || 0}
                  statusMessage={jobStatus?.message || ''}
                  records={jobResults?.records || []}
                  dark={dark}
                />
              </div>
            )}
          </div>
        )
      )}
    </div>
  );
}
