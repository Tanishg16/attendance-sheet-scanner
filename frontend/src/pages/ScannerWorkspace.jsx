import { useEffect, useState } from 'react';
import { CheckCircle2, FileSpreadsheet, Play, RefreshCw, AlertCircle } from 'lucide-react';
import {
  getProcessingStatus,
  startProcessing,
  uploadAttendancePdfs,
  uploadMasterExcel,
} from '../services/api';
import ScannedPdfViewer from '../components/ScannedPdfViewer';
import Verification from './Verification';

export default function ScannerWorkspace({ dark = true }) {
  // Excel state (Left panel)
  const [excelData, setExcelData] = useState(null);
  const [excelLoading, setExcelLoading] = useState(false);
  const [excelError, setExcelError] = useState('');
  const [updatedOnly, setUpdatedOnly] = useState(false);
  const [markValue, setMarkValue] = useState('P');
  const [targetDateCol, setTargetDateCol] = useState('');

  // PDF state (Right panel)
  const [pdfFiles, setPdfFiles] = useState([]);
  const [pdfUploadData, setPdfUploadData] = useState(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState('');

  // Processing state
  const [jobId, setJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);
  const [jobResults, setJobResults] = useState(null);

  const handleExcelSelect = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setExcelError('');
    setExcelLoading(true);
    try {
      const res = await uploadMasterExcel(file);
      setExcelData(res);
    } catch (err) {
      setExcelError(err.response?.data?.detail || 'Failed to read Master Excel.');
    } finally {
      setExcelLoading(false);
    }
  };

  const handlePdfSelect = async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    setPdfError('');
    setPdfLoading(true);
    setPdfFiles(files);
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
        if (res.status === 'completed' || res.status === 'failed') {
          return;
        }
        timer = setTimeout(poll, 750);
      } catch {
        // ignore transient poll errors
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
                  <div className="flex items-center gap-3">
                    <label className={`flex items-center gap-1.5 ${subText}`}>
                      <input
                        type="checkbox"
                        checked={updatedOnly}
                        onChange={(e) => setUpdatedOnly(e.target.checked)}
                      />
                      Updated Only
                    </label>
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
                                  className={`px-2.5 py-1.5 whitespace-nowrap ${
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
              <label
                className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-4 py-10 text-center transition ${dropCls}`}
              >
                <span className="text-sm font-medium">
                  {pdfLoading ? 'Uploading & inspecting PDF...' : 'Drag & drop your filled Attendance PDF'}
                </span>
                <span className={`mt-1 text-xs ${subText}`}>
                  Supports multi-page scanned PDFs and digital PDFs with handwritten In/Out &amp; signatures
                </span>
                <input type="file" accept=".pdf,application/pdf" multiple onChange={handlePdfSelect} className="hidden" />
              </label>
            ) : !jobId ? (
              <div className="space-y-4">
                <div className={`rounded-lg border p-3 text-xs ${dark ? 'border-slate-700 bg-slate-900/80' : 'border-slate-200 bg-slate-50'}`}>
                  <div className="flex items-center justify-between font-medium">
                    <span>
                      Uploaded: {pdfUploadData.files.map((f) => `${f.filename} (${f.page_count}p)`).join(', ')}
                    </span>
                    <label className="cursor-pointer text-cyan-400 hover:underline">
                      Change PDF
                      <input type="file" accept=".pdf,application/pdf" multiple onChange={handlePdfSelect} className="hidden" />
                    </label>
                  </div>
                </div>
                <ScannedPdfViewer files={pdfFiles} isScanning={false} dark={dark} />
              </div>
            ) : (
              <div>
                <div className="mb-2 flex items-center justify-between text-xs">
                  <span className="truncate font-medium">
                    Uploaded: {pdfUploadData.files[0]?.filename}
                  </span>
                  <label className="cursor-pointer text-cyan-400 hover:underline">
                    Change PDF
                    <input type="file" accept=".pdf,application/pdf" multiple onChange={handlePdfSelect} className="hidden" />
                  </label>
                </div>
                <ScannedPdfViewer
                  files={pdfFiles}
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
        />
      )}
    </div>
  );
}
