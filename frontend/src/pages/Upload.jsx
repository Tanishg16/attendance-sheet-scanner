import { useState } from 'react';
import { FileSpreadsheet, FileText, Upload as UploadIcon, CheckCircle2, AlertCircle, Eye } from 'lucide-react';
import { uploadAttendancePdfs, uploadMasterExcel, startProcessing } from '../services/api';
import PdfPreview from '../components/PdfPreview';

export default function Upload({ onStartProcessing }) {
  const [pdfFiles, setPdfFiles] = useState([]);
  const [pdfUploadData, setPdfUploadData] = useState(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState('');
  const [showPreview, setShowPreview] = useState(false);

  const [excelUploadData, setExcelUploadData] = useState(null);
  const [excelLoading, setExcelLoading] = useState(false);
  const [excelError, setExcelError] = useState('');

  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState('');

  const handlePdfSelect = async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    setPdfError('');
    setPdfLoading(true);
    setPdfFiles(files);
    try {
      const res = await uploadAttendancePdfs(files);
      setPdfUploadData(res);
    } catch (err) {
      setPdfUploadData(null);
      setPdfError(err.response?.data?.detail || 'Failed to upload attendance PDF(s).');
    } finally {
      setPdfLoading(false);
    }
  };

  const handleExcelSelect = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setExcelError('');
    setExcelLoading(true);
    try {
      const res = await uploadMasterExcel(file);
      setExcelUploadData(res);
    } catch (err) {
      setExcelUploadData(null);
      setExcelError(err.response?.data?.detail || 'Failed to read Master Excel workbook.');
    } finally {
      setExcelLoading(false);
    }
  };

  const handleProcess = async () => {
    if (!pdfUploadData || !excelUploadData) return;
    setStarting(true);
    setStartError('');
    try {
      const job = await startProcessing({
        batch_id: pdfUploadData.batch_id,
        excel_id: excelUploadData.excel_id,
      });
      onStartProcessing(job.job_id, pdfFiles);
    } catch (err) {
      setStartError(err.response?.data?.detail || 'Could not start processing.');
      setStarting(false);
    }
  };

  const canProcess = Boolean(pdfUploadData && excelUploadData && !pdfLoading && !excelLoading && !starting);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Upload Attendance Sheet &amp; Master Workbook</h2>
        <p className="mt-1 text-sm text-slate-500">
          Upload filled/scanned attendance PDF sheets and your existing Master Excel workbook to extract, verify, and update attendance.
        </p>

        <div className="mt-6 grid gap-6 md:grid-cols-2">
          {/* A. Attendance PDF */}
          <div className="flex flex-col rounded-xl border border-slate-200 bg-slate-50/50 p-5">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                <FileText className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-900">A. Attendance PDF</h3>
                <p className="text-xs text-slate-500">Scanned or digital PDFs (multiple supported)</p>
              </div>
            </div>

            <label className="mt-4 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-slate-300 bg-white px-4 py-6 text-center transition hover:border-indigo-400 hover:bg-indigo-50/30">
              <UploadIcon className="h-7 w-7 text-slate-400" />
              <span className="mt-2 text-sm font-medium text-slate-700">
                {pdfLoading ? 'Uploading & inspecting PDF...' : 'Click to select Attendance PDF(s)'}
              </span>
              <span className="mt-0.5 text-xs text-slate-400">.pdf files</span>
              <input
                type="file"
                accept=".pdf,application/pdf"
                multiple
                onChange={handlePdfSelect}
                className="hidden"
              />
            </label>

            {pdfError && (
              <div className="mt-3 flex items-start gap-2 rounded-lg bg-rose-50 p-2.5 text-xs text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{pdfError}</span>
              </div>
            )}

            {pdfUploadData && (
              <div className="mt-3 space-y-2 rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-900">
                <div className="flex items-center justify-between font-medium">
                  <span className="flex items-center gap-1.5">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    {pdfUploadData.files.length} PDF file(s) ready
                  </span>
                  {pdfFiles[0] && (
                    <button
                      type="button"
                      onClick={() => setShowPreview((v) => !v)}
                      className="inline-flex items-center gap-1 rounded bg-white px-2 py-0.5 text-xs font-medium text-indigo-600 shadow-xs hover:bg-indigo-50"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      {showPreview ? 'Hide Preview' : 'Preview'}
                    </button>
                  )}
                </div>
                <ul className="space-y-1 text-emerald-800">
                  {pdfUploadData.files.map((f) => (
                    <li key={f.file_id} className="flex justify-between">
                      <span className="truncate pr-2 font-medium">{f.filename}</span>
                      <span className="shrink-0">{f.page_count} page(s)</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {showPreview && pdfFiles[0] && <PdfPreview file={pdfFiles[0]} />}
          </div>

          {/* B. Master Excel */}
          <div className="flex flex-col rounded-xl border border-slate-200 bg-slate-50/50 p-5">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
                <FileSpreadsheet className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-900">B. Master Excel</h3>
                <p className="text-xs text-slate-500">Existing workbook (.xlsx or .xlsm)</p>
              </div>
            </div>

            <label className="mt-4 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-slate-300 bg-white px-4 py-6 text-center transition hover:border-emerald-400 hover:bg-emerald-50/30">
              <UploadIcon className="h-7 w-7 text-slate-400" />
              <span className="mt-2 text-sm font-medium text-slate-700">
                {excelLoading ? 'Validating workbook...' : 'Click to select Master Excel'}
              </span>
              <span className="mt-0.5 text-xs text-slate-400">.xlsx, .xlsm files</span>
              <input
                type="file"
                accept=".xlsx,.xlsm"
                onChange={handleExcelSelect}
                className="hidden"
              />
            </label>

            {excelError && (
              <div className="mt-3 flex items-start gap-2 rounded-lg bg-rose-50 p-2.5 text-xs text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{excelError}</span>
              </div>
            )}

            {excelUploadData && (
              <div className="mt-3 space-y-1.5 rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-900">
                <div className="flex items-center gap-1.5 font-medium">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span className="truncate">{excelUploadData.filename}</span>
                </div>
                <div className="grid grid-cols-2 gap-1 text-emerald-800">
                  <span>Primary Sheet:</span>
                  <span className="font-medium truncate">{excelUploadData.primary_sheet}</span>
                  <span>Employees:</span>
                  <span className="font-medium">{excelUploadData.employee_count}</span>
                  <span>Centers:</span>
                  <span className="font-medium">{excelUploadData.centers.length}</span>
                  <span>Date Columns:</span>
                  <span className="font-medium">{excelUploadData.date_columns.length}</span>
                </div>
              </div>
            )}
          </div>
        </div>

        {startError && (
          <div className="mt-4 flex items-center gap-2 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{startError}</span>
          </div>
        )}

        <div className="mt-6 flex items-center justify-between border-t border-slate-100 pt-5">
          <p className="text-xs text-slate-500">
            All OCR processing runs locally. Your original Master Excel file is never modified.
          </p>
          <button
            type="button"
            disabled={!canProcess}
            onClick={handleProcess}
            className="rounded-lg bg-indigo-600 px-6 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {starting ? 'Starting...' : 'Process Attendance'}
          </button>
        </div>
      </div>
    </div>
  );
}
