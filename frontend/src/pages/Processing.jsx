import { useEffect, useState } from 'react';
import { CheckCircle2, Loader2, Circle, AlertTriangle, Sparkles } from 'lucide-react';
import { getProcessingStatus } from '../services/api';
import LivePdfScanner from '../components/LivePdfScanner';

const STAGES = [
  'Validating files',
  'Reading attendance PDF',
  'Detecting attendance template',
  'Extracting printed information',
  'Recognizing handwritten In/Out Times',
  'Extracting handwritten role',
  'Detecting signature presence',
  'Reading Master Excel',
  'Matching employee records',
  'Preparing attendance updates',
  'Ready for verification',
];

export default function Processing({ jobId, pdfFiles = [], onComplete, onBack }) {
  const [status, setStatus] = useState(null);
  const [pollError, setPollError] = useState('');

  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer = null;

    const poll = async () => {
      try {
        const res = await getProcessingStatus(jobId);
        if (!active) return;
        setStatus(res);
        if (res.status === 'completed') {
          setTimeout(() => {
            if (active) onComplete(jobId);
          }, 700);
          return;
        }
        if (res.status === 'failed') {
          return;
        }
        timer = setTimeout(poll, 750);
      } catch (err) {
        if (!active) return;
        setPollError(err.response?.data?.detail || 'Lost connection to processing service.');
      }
    };

    poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [jobId, onComplete]);

  const currentIdx = status?.stage_index || 1;
  const pct = status?.progress_percent || 0;
  const isFailed = status?.status === 'failed' || Boolean(pollError);
  const isScanning = !isFailed && status?.status !== 'completed';
  const recentRecords = status?.recent_records || [];

  return (
    <div className="mx-auto max-w-6xl">
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Live Laser PDF Scanner */}
        <div className="lg:col-span-5">
          <LivePdfScanner
            files={pdfFiles}
            currentPage={status?.current_page || 1}
            totalPages={status?.total_pages || 1}
            isScanning={isScanning}
          />
        </div>

        {/* Right: Real-time 11-Stage Pipeline & Glitter Scanned Feed */}
        <div className="space-y-5 lg:col-span-7">
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">Processing Attendance</h2>
                <p className="mt-1 text-sm text-slate-500">
                  {status?.message || 'Initializing local OCR and Excel matching pipeline...'}
                </p>
              </div>
              <span className="text-lg font-bold text-indigo-600">{pct}%</span>
            </div>

            <div className="mt-4 h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                className={`h-full transition-all duration-300 ${
                  isFailed ? 'bg-rose-500' : 'bg-gradient-to-r from-indigo-600 via-cyan-500 to-emerald-500'
                }`}
                style={{ width: `${pct}%` }}
              />
            </div>

            <div className="mt-5 grid gap-1.5 sm:grid-cols-2">
              {STAGES.map((label, i) => {
                const stepNum = i + 1;
                const done = status?.status === 'completed' || stepNum < currentIdx;
                const active = !done && stepNum === currentIdx && !isFailed;
                return (
                  <div
                    key={label}
                    className={`flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs ${
                      active
                        ? 'glitter-badge bg-indigo-50 font-semibold text-indigo-900 ring-1 ring-indigo-200'
                        : done
                        ? 'text-slate-700'
                        : 'text-slate-400'
                    }`}
                  >
                    {done ? (
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    ) : active ? (
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-600" />
                    ) : (
                      <Circle className="h-3.5 w-3.5 shrink-0 text-slate-300" />
                    )}
                    <span className="truncate">
                      {stepNum}. {label}
                    </span>
                  </div>
                );
              })}
            </div>

            {isFailed && (
              <div className="mt-5 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4 text-rose-600" />
                  Processing Error
                </div>
                <p className="mt-1">{status?.error || pollError}</p>
                <button
                  type="button"
                  onClick={onBack}
                  className="mt-3 rounded-lg bg-white px-4 py-1.5 text-xs font-semibold text-rose-700 shadow-xs hover:bg-rose-100"
                >
                  Back to Upload
                </button>
              </div>
            )}
          </div>

          {/* Live Glitter-Highlighted Scanned Records Feed */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                <Sparkles className="h-4 w-4 text-cyan-600" />
                Live Scanned Records ({recentRecords.length})
              </h3>
              <span className="text-xs text-slate-400">Highlighting extracted entries in real time</span>
            </div>

            {recentRecords.length === 0 ? (
              <p className="mt-3 text-xs text-slate-400">
                Waiting for first page OCR extraction...
              </p>
            ) : (
              <div className="mt-3 max-h-56 space-y-1.5 overflow-y-auto pr-1">
                {recentRecords.map((r) => (
                  <div
                    key={r.serial_number}
                    className="glitter-row flex items-center justify-between rounded-lg border border-cyan-200/80 bg-cyan-50/40 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="font-mono font-semibold text-indigo-700">#{r.serial_number}</span>
                      <span className="font-semibold text-slate-900">{r.employee_name}</span>
                      <span className="font-mono text-slate-500">{r.contact_masked}</span>
                    </div>
                    <div className="flex items-center gap-2 text-[11px]">
                      <span className="rounded bg-white/80 px-1.5 py-0.5 font-medium text-slate-700 ring-1 ring-slate-200">
                        In: {r.in_time || '—'}
                      </span>
                      <span className="rounded bg-white/80 px-1.5 py-0.5 font-medium text-slate-700 ring-1 ring-slate-200">
                        Out: {r.out_time || '—'}
                      </span>
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-semibold text-indigo-700">
                        {r.role || '—'}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
