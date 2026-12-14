import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Code2,
  Download,
  Eye,
  FileSpreadsheet,
  Save,
  Search,
  X,
} from 'lucide-react';
import {
  apiUrl,
  approveRecords,
  commitOcrJsonToExcel,
  downloadFromApi,
  generateUpdatedExcel,
  getExcelEmployees,
  getJobResults,
  getOcrJson,
  updateRecord,
} from '../services/api';

const CONF_BADGE = {
  high: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  medium: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  low: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
};

const MATCH_BADGE = {
  matched: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  ambiguous: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  unmatched: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  duplicate_pdf: 'bg-purple-500/15 text-purple-400 border-purple-500/30',
  duplicate_excel: 'bg-orange-500/15 text-orange-400 border-orange-500/30',
  center_mismatch: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
};

const VERIFY_BADGE = {
  approved: 'bg-emerald-600 text-white',
  pending: 'bg-slate-600 text-slate-100',
  needs_review: 'bg-amber-500/20 text-amber-300',
  rejected: 'bg-rose-500/20 text-rose-300',
};

export default function Verification({
  jobId,
  dark = true,
  targetDateColProp = '',
  markValueProp = 'P',
  onResultsLoaded,
  onExcelUpdated,
}) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('all');

  const [targetDateCol, setTargetDateCol] = useState('');
  const [customDateCol, setCustomDateCol] = useState('');
  const [overwriteExisting, setOverwriteExisting] = useState(false);

  const [cropModal, setCropModal] = useState(null);
  const [matchModalRec, setMatchModalRec] = useState(null);
  const [empSearch, setEmpSearch] = useState('');
  const [empResults, setEmpResults] = useState([]);

  const [approving, setApproving] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [committingJson, setCommittingJson] = useState(false);
  const [showOcrJson, setShowOcrJson] = useState(false);
  const [ocrJson, setOcrJson] = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [statusNotice, setStatusNotice] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const loadResults = useCallback(async () => {
    try {
      const res = await getJobResults(jobId);
      setData(res);
      onResultsLoaded?.(res);
      if (targetDateColProp) {
        setTargetDateCol(targetDateColProp);
      } else if (res.selected_date_column) {
        setTargetDateCol(res.selected_date_column);
      } else if (res.excel_date_columns?.length) {
        setTargetDateCol(res.excel_date_columns[res.excel_date_columns.length - 1]);
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to load verification results.');
    } finally {
      setLoading(false);
    }
  }, [jobId, targetDateColProp, onResultsLoaded]);

  useEffect(() => {
    loadResults();
  }, [loadResults]);

  useEffect(() => {
    if (!matchModalRec) return;
    let active = true;
    (async () => {
      try {
        const res = await getExcelEmployees(jobId, empSearch, '');
        if (active) setEmpResults(res.employees || []);
      } catch {
        // ignore
      }
    })();
    return () => {
      active = false;
    };
  }, [matchModalRec, empSearch, jobId]);

  const handleFieldSave = async (recordId, patch) => {
    setErrorMsg('');
    setStatusNotice('');
    try {
      await updateRecord(recordId, patch);
      await loadResults();
      if (patch.verification_status === 'approved') {
        const finalCol = customDateCol.trim() || targetDateCol;
        if (finalCol) {
          const genRes = await generateUpdatedExcel(jobId, {
            target_date_column: finalCol,
            attendance_mark_value: markValueProp || 'P',
            overwrite_existing: overwriteExisting,
          });
          setExportResult(genRes);
          onExcelUpdated?.(genRes);
          setStatusNotice(`Record approved & Master Excel updated (${genRes.written_count} marked).`);
        }
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to update record.');
    }
  };

  const handleApproveAllEligible = async () => {
    setApproving(true);
    setErrorMsg('');
    setStatusNotice('');
    try {
      const appRes = await approveRecords(jobId, null);
      await loadResults();
      if (appRes.approved_count > 0) {
        const finalCol = customDateCol.trim() || targetDateCol;
        if (finalCol) {
          const genRes = await generateUpdatedExcel(jobId, {
            target_date_column: finalCol,
            attendance_mark_value: markValueProp || 'P',
            overwrite_existing: overwriteExisting,
          });
          setExportResult(genRes);
          onExcelUpdated?.(genRes);
          setStatusNotice(
            `Approved ${appRes.approved_count} record(s) & updated Master Excel (${genRes.written_count} written).`,
          );
        } else {
          setStatusNotice(`Approved ${appRes.approved_count} record(s). Select a date column to update Excel.`);
        }
      } else {
        setStatusNotice(
          `0 eligible records to approve (${appRes.skipped_count} skipped: ${
            appRes.skipped_reasons?.slice(0, 2).join('; ') || 'check unmatched/missing times'
          }).`,
        );
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Approval failed.');
    } finally {
      setApproving(false);
    }
  };

  const handleGenerateExcel = async () => {
    const finalCol = customDateCol.trim() || targetDateCol;
    if (!finalCol) {
      setErrorMsg('Please select or enter a target date column before generating Excel.');
      return;
    }
    setGenerating(true);
    setErrorMsg('');
    setStatusNotice('');
    try {
      const res = await generateUpdatedExcel(jobId, {
        target_date_column: finalCol,
        attendance_mark_value: markValueProp || 'P',
        overwrite_existing: overwriteExisting,
      });
      setExportResult(res);
      onExcelUpdated?.(res);
      await loadResults();
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to generate updated Excel.');
    } finally {
      setGenerating(false);
    }
  };

  const handleToggleOcrJson = async () => {
    if (showOcrJson) {
      setShowOcrJson(false);
      return;
    }
    try {
      const res = await getOcrJson(jobId);
      setOcrJson(res);
      setShowOcrJson(true);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to load OCR JSON.');
    }
  };

  const handlePermanentUpdate = async () => {
    const finalCol = customDateCol.trim() || targetDateCol;
    if (!finalCol) {
      setErrorMsg('Please select or enter a target date column before updating Master Excel.');
      return;
    }
    setCommittingJson(true);
    setErrorMsg('');
    setStatusNotice('');
    try {
      const res = await commitOcrJsonToExcel(jobId, {
        target_date_column: finalCol,
        attendance_mark_value: markValueProp || 'P',
        overwrite_existing: overwriteExisting,
        require_ink_valid: true,
      });
      setExportResult(res);
      if (res.ocr_json) setOcrJson(res.ocr_json);
      setStatusNotice(
        `Permanently updated ${res.written_count} ink-valid record(s) in Master Excel (${finalCol}).`,
      );
      await onExcelUpdated?.(res);
      await loadResults();
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to permanently update Master Excel.');
    } finally {
      setCommittingJson(false);
    }
  };

  if (loading) {
    return (
      <div className={`py-10 text-center text-sm ${dark ? 'text-slate-400' : 'text-slate-500'}`}>
        Loading extracted records...
      </div>
    );
  }

  if (!data) {
    return <div className="py-10 text-center text-sm text-rose-500">{errorMsg || 'No data found.'}</div>;
  }

  const summary = data.summary || {};
  const records = data.records || [];

  const filteredRecords = records.filter((r) => {
    if (filter === 'needs_review') return r.verification_status === 'needs_review';
    if (filter === 'low_conf') return r.confidence_level === 'low';
    if (filter === 'unmatched')
      return ['unmatched', 'ambiguous', 'center_mismatch'].includes(r.matching_status);
    if (filter === 'duplicates')
      return ['duplicate_pdf', 'duplicate_excel'].includes(r.matching_status);
    if (filter === 'approved') return r.verification_status === 'approved';
    return true;
  });

  const cardBg = dark ? 'border-slate-800 bg-slate-900/90' : 'border-slate-200 bg-white';
  const textMain = dark ? 'text-slate-100' : 'text-slate-900';
  const textSub = dark ? 'text-slate-400' : 'text-slate-500';
  const inputCls = dark
    ? 'border-slate-700 bg-slate-800 text-slate-100'
    : 'border-slate-300 bg-white text-slate-900';

  return (
    <div className="space-y-4">
      {/* Summary Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        {[
          { label: 'Total Extracted', val: summary.total, color: dark ? 'text-white' : 'text-slate-900' },
          { label: 'Matched', val: summary.matched, color: 'text-emerald-400' },
          { label: 'Ambiguous', val: summary.ambiguous, color: 'text-amber-400' },
          { label: 'Unmatched', val: summary.unmatched, color: 'text-rose-400' },
          { label: 'Duplicates', val: summary.duplicates, color: 'text-purple-400' },
          { label: 'Low OCR Conf', val: summary.low_confidence, color: 'text-rose-400' },
          { label: 'Approved', val: summary.approved, color: 'text-cyan-400' },
        ].map((card) => (
          <div key={card.label} className={`rounded-xl border p-3 ${cardBg}`}>
            <div className={`text-[11px] font-medium ${textSub}`}>{card.label}</div>
            <div className={`mt-1 text-xl font-bold ${card.color}`}>{card.val ?? 0}</div>
          </div>
        ))}
      </div>

      {/* Date Column Mapping & Export Bar */}
      <div className={`rounded-xl border p-4 ${cardBg}`}>
        {data.date_match_warning && (
          <div className="mb-3 flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-300">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>{data.date_match_warning}</span>
          </div>
        )}

        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className={`block text-xs font-medium ${textSub}`}>Target Excel Date Column</label>
              <select
                value={targetDateCol}
                onChange={(e) => {
                  setTargetDateCol(e.target.value);
                  setCustomDateCol('');
                }}
                className={`mt-1 rounded-lg border px-3 py-1.5 text-xs ${inputCls}`}
              >
                {targetDateCol && !data.excel_date_columns.includes(targetDateCol) && (
                  <option value={targetDateCol}>{targetDateCol} (New)</option>
                )}
                {data.excel_date_columns.map((col) => (
                  <option key={col} value={col}>
                    {col}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className={`block text-xs font-medium ${textSub}`}>Or New Date Column Header</label>
              <input
                type="text"
                placeholder="e.g. 27th Nov'26"
                value={customDateCol}
                onChange={(e) => setCustomDateCol(e.target.value)}
                className={`mt-1 w-40 rounded-lg border px-3 py-1.5 text-xs ${inputCls}`}
              />
            </div>
            <label className={`flex items-center gap-2 pb-1.5 text-xs ${textSub}`}>
              <input
                type="checkbox"
                checked={overwriteExisting}
                onChange={(e) => setOverwriteExisting(e.target.checked)}
              />
              Overwrite existing
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={handleToggleOcrJson}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                dark
                  ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700'
                  : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
              }`}
            >
              <Code2 className="h-4 w-4 text-cyan-400" />
              {showOcrJson ? 'Hide OCR JSON' : 'View OCR JSON'}
            </button>
            <button
              type="button"
              onClick={handlePermanentUpdate}
              disabled={committingJson}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-cyan-500 disabled:opacity-50"
            >
              <Save className="h-4 w-4" />
              {committingJson ? 'Updating...' : 'Update Permanently'}
            </button>
            <button
              type="button"
              onClick={handleApproveAllEligible}
              disabled={approving}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-4 py-2 text-xs font-semibold text-emerald-400 hover:bg-emerald-500/25 disabled:opacity-50"
            >
              <CheckCircle2 className="h-4 w-4" />
              {approving ? 'Approving...' : 'Approve Eligible Records'}
            </button>
            <button
              type="button"
              onClick={handleGenerateExcel}
              disabled={generating || summary.approved === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <FileSpreadsheet className="h-4 w-4" />
              {generating ? 'Generating...' : 'Generate Updated Excel'}
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="mt-3 rounded-lg bg-rose-500/15 p-2.5 text-xs text-rose-300">{errorMsg}</div>
        )}

        {statusNotice && !exportResult && (
          <div className="mt-3 rounded-lg border border-cyan-500/40 bg-cyan-500/15 p-2.5 text-xs text-cyan-200">
            {statusNotice}
          </div>
        )}

        {exportResult && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/40 bg-emerald-500/15 p-3 text-xs text-emerald-200">
            <div>
              <span className="font-semibold">Updated Excel generated:</span>{' '}
              {exportResult.written_count} attendance cell(s) written, {exportResult.skipped_existing} existing skipped.
            </div>
            <a
              href={apiUrl(exportResult.download_url)}
              download={exportResult.filename}
              onClick={(e) => {
                e.preventDefault();
                downloadFromApi(exportResult.download_url, exportResult.filename).catch((err) =>
                  setErrorMsg(err?.message || 'Download failed.'),
                );
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <Download className="h-4 w-4" />
              Download {exportResult.filename}
            </a>
          </div>
        )}

        {showOcrJson && ocrJson && (
          <div className={`mt-3 rounded-lg border p-3 text-xs ${dark ? 'border-slate-700 bg-slate-950/90 text-slate-200' : 'border-slate-300 bg-slate-50 text-slate-800'}`}>
            <div className="mb-2 flex items-center justify-between font-semibold">
              <span>
                Structured OCR JSON ({ocrJson.summary?.ink_valid_records || 0}/{ocrJson.summary?.total_records || 0} ink-valid)
              </span>
            </div>
            <pre className="max-h-64 overflow-auto text-[11px] leading-relaxed">
              {JSON.stringify(ocrJson, null, 2)}
            </pre>
          </div>
        )}
      </div>

      {/* Filter Tabs */}
      <div className="flex flex-wrap gap-1.5">
        {[
          { id: 'all', label: `All (${records.length})` },
          { id: 'needs_review', label: `Needs Review (${summary.needs_review ?? 0})` },
          { id: 'low_conf', label: `Low Confidence (${summary.low_confidence ?? 0})` },
          {
            id: 'unmatched',
            label: `Unmatched / Ambiguous (${(summary.unmatched ?? 0) + (summary.ambiguous ?? 0) + (summary.center_mismatch ?? 0)})`,
          },
          { id: 'duplicates', label: `Duplicates (${summary.duplicates ?? 0})` },
          { id: 'approved', label: `Approved (${summary.approved ?? 0})` },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setFilter(tab.id)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              filter === tab.id
                ? 'bg-indigo-600 text-white'
                : dark
                ? 'border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Records Table */}
      <div className={`overflow-x-auto rounded-xl border ${cardBg}`}>
        <table className="min-w-full divide-y divide-slate-800 text-left text-xs">
          <thead
            className={`text-[11px] font-semibold uppercase tracking-wider ${
              dark ? 'bg-slate-800/80 text-slate-400' : 'bg-slate-50 text-slate-600'
            }`}
          >
            <tr>
              <th className="px-3 py-3">S.No</th>
              <th className="px-3 py-3">Employee Name</th>
              <th className="px-3 py-3">Contact</th>
              <th className="px-3 py-3">Aadhaar</th>
              <th className="px-3 py-3">Center</th>
              <th className="px-3 py-3">Date</th>
              <th className="px-3 py-3">In Time</th>
              <th className="px-3 py-3">Out Time</th>
              <th className="px-3 py-3">Role</th>
              <th className="px-3 py-3">Signature</th>
              <th className="px-3 py-3">Matching Status</th>
              <th className="px-3 py-3">OCR Conf</th>
              <th className="px-3 py-3">Verification</th>
              <th className="px-3 py-3">Source</th>
            </tr>
          </thead>
          <tbody className={`divide-y ${dark ? 'divide-slate-800' : 'divide-slate-100'}`}>
            {filteredRecords.map((rec) => (
              <tr
                key={rec.record_id}
                className={`transition ${
                  rec.matching_status === 'matched' || rec.verification_status === 'approved'
                    ? 'glitter-row'
                    : rec.matching_status === 'unmatched'
                    ? 'glitter-row-red'
                    : ''
                }`}
              >
                <td className={`px-3 py-2.5 font-medium ${textSub}`}>#{rec.serial_number}</td>
                <td className="px-3 py-2.5">
                  <div className={`font-semibold ${textMain}`}>{rec.employee_name}</div>
                  {rec.matched_employee_name && (
                    <div className={`text-[11px] ${textSub}`}>
                      Excel: {rec.matched_employee_name} (Row {rec.matched_excel_row})
                    </div>
                  )}
                  {rec.notes?.length > 0 && (
                    <div className="mt-0.5 text-[10px] text-amber-400">{rec.notes[0]}</div>
                  )}
                </td>
                <td className={`px-3 py-2.5 font-mono ${textSub}`}>{rec.contact_number || rec.contact_masked || '—'}</td>
                <td className={`px-3 py-2.5 font-mono ${textSub}`}>{rec.aadhaar_number || rec.aadhaar_masked || '—'}</td>
                <td className={`px-3 py-2.5 ${textSub}`}>{rec.center_name}</td>
                <td className={`px-3 py-2.5 whitespace-nowrap ${textSub}`}>{rec.attendance_date}</td>
                <td className="px-3 py-2.5">
                  <input
                    type="text"
                    defaultValue={rec.in_time}
                    onBlur={(e) => {
                      if (e.target.value !== rec.in_time) {
                        handleFieldSave(rec.record_id, { in_time: e.target.value });
                      }
                    }}
                    className={`w-20 rounded border px-1.5 py-1 text-xs focus:border-indigo-500 focus:outline-none ${inputCls}`}
                  />
                </td>
                <td className="px-3 py-2.5">
                  <input
                    type="text"
                    defaultValue={rec.out_time}
                    onBlur={(e) => {
                      if (e.target.value !== rec.out_time) {
                        handleFieldSave(rec.record_id, { out_time: e.target.value });
                      }
                    }}
                    className={`w-20 rounded border px-1.5 py-1 text-xs focus:border-indigo-500 focus:outline-none ${inputCls}`}
                  />
                </td>
                <td className="px-3 py-2.5">
                  <input
                    type="text"
                    defaultValue={rec.role}
                    onBlur={(e) => {
                      if (e.target.value !== rec.role) {
                        handleFieldSave(rec.record_id, { role: e.target.value });
                      }
                    }}
                    className={`w-14 rounded border px-1.5 py-1 text-xs uppercase focus:border-indigo-500 focus:outline-none ${inputCls}`}
                  />
                </td>
                <td className="px-3 py-2.5">
                  <span
                    className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      rec.signature_present
                        ? 'bg-emerald-500/15 text-emerald-400'
                        : 'bg-rose-500/15 text-rose-400'
                    }`}
                  >
                    {rec.signature_present ? 'Ink Present' : 'Missing'}
                  </span>
                </td>
                <td className="px-3 py-2.5">
                  <div className="flex flex-col items-start gap-1">
                    <span
                      className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                        MATCH_BADGE[rec.matching_status] || ''
                      }`}
                    >
                      {rec.matching_status.replace('_', ' ')}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setEmpSearch('');
                        setMatchModalRec(rec);
                      }}
                      className="text-[11px] font-medium text-cyan-400 hover:underline"
                    >
                      {rec.matched_excel_row ? 'Change Match' : 'Select Match'}
                    </button>
                  </div>
                </td>
                <td className="px-3 py-2.5">
                  <span
                    className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                      CONF_BADGE[rec.confidence_level] || ''
                    }`}
                  >
                    {rec.confidence_level} ({Math.round(rec.ocr_confidence * 100)}%)
                  </span>
                </td>
                <td className="px-3 py-2.5">
                  <div className="flex items-center gap-1">
                    <span
                      className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        VERIFY_BADGE[rec.verification_status] || ''
                      }`}
                    >
                      {rec.verification_status.replace('_', ' ')}
                    </span>
                    {rec.verification_status !== 'approved' && rec.matched_excel_row && (
                      <button
                        type="button"
                        title="Approve record"
                        onClick={() =>
                          handleFieldSave(rec.record_id, { verification_status: 'approved' })
                        }
                        className="rounded p-1 text-emerald-400 hover:bg-emerald-500/20"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                    )}
                    {rec.verification_status === 'approved' && (
                      <button
                        type="button"
                        title="Revert to review"
                        onClick={() =>
                          handleFieldSave(rec.record_id, { verification_status: 'needs_review' })
                        }
                        className="rounded p-1 text-slate-400 hover:bg-slate-700"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </td>
                <td className="px-3 py-2.5">
                  {rec.row_crop_url && (
                    <button
                      type="button"
                      onClick={() => setCropModal(rec)}
                      className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-[11px] font-medium ${
                        dark
                          ? 'border-slate-700 text-slate-300 hover:bg-slate-800'
                          : 'border-slate-200 text-slate-700 hover:bg-slate-100'
                      }`}
                    >
                      <Eye className="h-3 w-3" />
                      Row
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Row Crop Inspection Modal */}
      {cropModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className={`w-full max-w-3xl rounded-xl border p-5 shadow-xl ${cardBg}`}>
            <div className="flex items-center justify-between border-b border-slate-700 pb-3">
              <div>
                <h3 className={`text-sm font-semibold ${textMain}`}>
                  Source PDF Row #{cropModal.serial_number} — {cropModal.employee_name}
                </h3>
                <p className={`text-xs ${textSub}`}>
                  {cropModal.source_file} (Page {cropModal.page_number}, Row {cropModal.row_index})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setCropModal(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="mt-4 overflow-auto rounded border border-slate-700 bg-slate-950 p-2">
              <img src={apiUrl(cropModal.row_crop_url)} alt="PDF Row Crop" className="mx-auto max-w-full" />
            </div>
          </div>
        </div>
      )}

      {/* Manual Employee Matching Modal */}
      {matchModalRec && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className={`w-full max-w-2xl rounded-xl border p-5 shadow-xl ${cardBg}`}>
            <div className="flex items-center justify-between border-b border-slate-700 pb-3">
              <div>
                <h3 className={`text-sm font-semibold ${textMain}`}>
                  Match Employee for #{matchModalRec.serial_number} {matchModalRec.employee_name}
                </h3>
                <p className={`text-xs ${textSub}`}>
                  Contact: {matchModalRec.contact_number || matchModalRec.contact_masked} | Aadhaar: {matchModalRec.aadhaar_number || matchModalRec.aadhaar_masked} | Center: {matchModalRec.center_name}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setMatchModalRec(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {matchModalRec.match_candidates?.length > 0 && (
              <div className="mt-3">
                <div className={`text-xs font-semibold ${textSub}`}>Suggested Candidates</div>
                <div className="mt-1.5 space-y-1.5">
                  {matchModalRec.match_candidates.map((c) => (
                    <button
                      key={c.row_number}
                      type="button"
                      onClick={async () => {
                        await handleFieldSave(matchModalRec.record_id, {
                          matched_excel_row: c.row_number,
                        });
                        setMatchModalRec(null);
                      }}
                      className="flex w-full items-center justify-between rounded-lg border border-slate-700 px-3 py-2 text-left text-xs hover:border-cyan-400 hover:bg-cyan-500/10"
                    >
                      <div>
                        <span className={`font-semibold ${textMain}`}>{c.employee_name}</span>{' '}
                        <span className={textSub}>({c.center_name})</span>
                        <div className={`text-[11px] ${textSub}`}>
                          Row {c.row_number} · {c.contact_number || c.contact_masked} · {c.aadhaar_number || c.aadhaar_masked} · {c.match_reason}
                        </div>
                      </div>
                      <span className="rounded bg-cyan-500/20 px-2 py-0.5 font-medium text-cyan-300">
                        Select
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="mt-4">
              <div className="relative">
                <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search Master Excel by name or mobile..."
                  value={empSearch}
                  onChange={(e) => setEmpSearch(e.target.value)}
                  className={`w-full rounded-lg border py-2 pl-9 pr-3 text-xs focus:border-cyan-500 focus:outline-none ${inputCls}`}
                />
              </div>
              <div className="mt-2 max-h-56 space-y-1 overflow-y-auto">
                {empResults.map((emp) => (
                  <button
                    key={emp.row_number}
                    type="button"
                    onClick={async () => {
                      await handleFieldSave(matchModalRec.record_id, {
                        matched_excel_row: emp.row_number,
                      });
                      setMatchModalRec(null);
                    }}
                    className="flex w-full items-center justify-between rounded border border-slate-800 px-3 py-1.5 text-left text-xs hover:bg-slate-800"
                  >
                    <div>
                      <span className={`font-medium ${textMain}`}>{emp.employee_name}</span>
                      <span className={`ml-2 ${textSub}`}>Row {emp.row_number}</span>
                      <div className={`text-[11px] ${textSub}`}>
                        {emp.center_name} · {emp.contact_number || emp.contact_masked} · {emp.aadhaar_number || emp.aadhaar_masked}
                      </div>
                    </div>
                    <span className="text-cyan-400">Select</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
