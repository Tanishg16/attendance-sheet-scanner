import { useEffect, useState } from 'react';
import { CheckCircle2, Database, Download, FileSpreadsheet, FolderOpen, Play, RefreshCw, AlertCircle, Trash2, Upload } from 'lucide-react';
import {
  deleteSavedMasterExcel,
  getProcessingStatus,
  listSavedMasterExcels,
  selectSavedMasterExcel,
  startProcessing,
  uploadAttendancePdfs,
  uploadMasterExcel,
  updateMasterExcelCell,
} from '../services/api';
import ScannedPdfViewer from '../components/ScannedPdfViewer';
import Verification from './Verification';

export default function ScannerWorkspace({ dark = true }) {
  // Excel state (Left panel)
  const [savedExcels, setSavedExcels] = useState([]);
  const [excelData, setExcelData] = useState(null);
  const [excelLoading, setExcelLoading] = useState(false);
  const [excelError, setExcelError] = useState('');
  const [updatedOnly, setUpdatedOnly] = useState(false);
  const [markValue, setMarkValue] = useState('P');
  const [targetDateCol, setTargetDateCol] = useState('');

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
  }, []);

  // PDF state (Right panel)
  const [pdfFiles, setPdfFiles] = useState([]);
  const [pdfUploadData, setPdfUploadData] = useState(null);
  const [activePdfIndex, setActivePdfIndex] = useState(0);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState('');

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
    try {
      const res = await startProcessing({
        batch_id: pdfUploadData.batch_id,
        excel_id: excelData.excel_id,
        target_date_column: targetDateCol || null,
        attendance_mark_value: markValue,
      });
      setJobId(res.job_id);
      setJobStatus(res);
      setJobResults(null);
    } catch (err) {
      setPdfError(err.response?.data?.detail || 'Could not start processing.');
    }
  };

  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer = null;

    const poll = async () => {
      try {
        const res = await getProcessingStatus(jobId);
        if (!active) return;
        setJobStatus(res);
        if (res.status === 'failed') {
          setPdfError(res.error || res.message || 'Processing failed.');
          return;
        }
        if (res.status === 'completed') {
          return;
        }
        timer = setTimeout(poll, 750);
      } catch (err) {
        if (!active) return;
        if (err?.response?.status === 404) {
          setPdfError('Processing job expired or server restarted. Please scan again.');
          setJobStatus((prev) => (prev ? { ...prev, status: 'failed' } : null));
          return;
        }
        // Retry on transient poll errors instead of freezing at 23%
        timer = setTimeout(poll, 1500);
      }
    };
    poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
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

      {/* Side-by-Side Split Panels */}
      <div className="grid gap-5 lg:grid-cols-2">
        {/* LEFT PANEL: 1. Master Attendance Excel (Left) */}
        <div className={`flex flex-col justify-between rounded-xl border p-5 shadow-sm ${panelCls}`}>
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
                      href={latestExport?.download_url || `/api/master-excel/${excelData.excel_id}/download`}
                      download={latestExport?.filename || excelData.filename}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                    >
                      <Download className="h-3 w-3" />
                      Download Excel
                    </a>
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

                {/* Scrollable Full Excel Sheet Preview */}
                <div
                  className={`max-h-[320px] overflow-auto rounded-lg border text-[11px] ${
                    dark ? 'border-slate-800 bg-slate-950/70' : 'border-slate-200 bg-slate-50'
                  }`}
                >
                  <table className="min-w-full divide-y divide-slate-800 text-left">
                    <thead className={dark ? 'sticky top-0 z-10 bg-slate-900 text-slate-300' : 'sticky top-0 z-10 bg-slate-100 text-slate-700'}>
                      <tr>
                        <th className="px-2 py-2 text-slate-500">#</th>
                        {(excelData.preview_headers || []).map((hdr, idx) => (
                          <th key={idx} className="px-2.5 py-2 whitespace-nowrap font-semibold">
                            {hdr || `Col ${idx + 1}`}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className={dark ? 'divide-y divide-slate-800/70' : 'divide-y divide-slate-200'}>
                      {previewRows.map((r) => {
                        const isMatched = matchedRowSet.has(r.row_number);
                        return (
                          <tr
                            key={r.row_number}
                            className={isMatched ? 'bg-emerald-500/15 text-emerald-200' : ''}
                          >
                            <td className="px-2 py-1.5 font-mono text-slate-500">{r.row_number}</td>
                            {(r.cells || []).map((val, cIdx) => {
                              const isPresent = val === 'P';
                              return (
                                <td
                                  key={cIdx}
                                  contentEditable
                                  suppressContentEditableWarning
                                  onBlur={async (e) => {
                                    const nextVal = e.currentTarget.textContent.trim();
                                    if (nextVal !== String(val || '').trim() && excelData?.excel_id) {
                                      try {
                                        const updated = await updateMasterExcelCell(excelData.excel_id, {
                                          row_number: r.row_number,
                                          col_index: cIdx,
                                          value: nextVal,
                                        });
                                        setExcelData(updated);
                                      } catch {
                                        // ignore
                                      }
                                    }
                                  }}
                                  className={`px-2.5 py-1.5 whitespace-nowrap outline-none focus:ring-1 focus:ring-cyan-400 ${
                                    isPresent
                                      ? 'bg-emerald-500/20 text-center font-semibold text-emerald-300'
                                      : ''
                                  }`}
                                >
                                  {val}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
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

        {/* RIGHT PANEL: 2. Filled Attendance PDF / Photo (Right) */}
        <div className={`flex flex-col justify-between rounded-xl border p-5 shadow-sm ${panelCls}`}>
          <div>
            <div className="mb-4 flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">2. Filled Attendance PDF / Photo (Right)</h2>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                PaddleOCR Online (ONNX v4)
              </span>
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
            <span className={`text-xs ${subText}`}>
              Local ONNX OCR — zero external data transfer
            </span>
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
    </div>
  );
}
