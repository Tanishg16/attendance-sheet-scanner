import { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
import { Layers, Loader2, Sparkles } from 'lucide-react';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

export default function ScannedPdfViewer({
  files = [],
  activeFileIndex = 0,
  activeFilePageOffset = 0,
  currentPage = 1,
  totalPages = 1,
  isScanning = false,
  progressPercent = 0,
  statusMessage = '',
  records = [],
  dark = true,
}) {
  const canvasRef = useRef(null);
  const multiCanvasRefs = useRef({});
  const pageBoxRefs = useRef({});
  const [viewPage, setViewPage] = useState(1);
  const [numPages, setNumPages] = useState(totalPages || 1);
  const [glitterOn, setGlitterOn] = useState(true);
  const [scrollAll, setScrollAll] = useState(true);
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    if (!isScanning) {
      setElapsedSec(0);
      return;
    }
    setElapsedSec(0);
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [isScanning]);

  const selectedFile = files[activeFileIndex] || files[0];
  const localScanPage = Math.max(1, currentPage - activeFilePageOffset);
  const activePage = isScanning ? localScanPage : viewPage;
  const useScrollAll = !isScanning && scrollAll && numPages > 1;

  useEffect(() => {
    setViewPage(1);
  }, [activeFileIndex, files]);

  // Single-page render (used during scanning or when Single Page mode is selected)
  useEffect(() => {
    if (!selectedFile || useScrollAll) return;
    let cancelled = false;
    let pdfDoc = null;

    (async () => {
      try {
        const buf = await selectedFile.arrayBuffer();
        pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
        if (cancelled) return;
        setNumPages(pdfDoc.numPages);
        const targetPage = Math.min(Math.max(1, activePage), pdfDoc.numPages);
        const page = await pdfDoc.getPage(targetPage);
        const viewport = page.getViewport({ scale: 1.0 });
        const canvas = canvasRef.current;
        if (!canvas || cancelled) return;
        const ctx = canvas.getContext('2d');
        canvas.height = viewport.height;
        canvas.width = viewport.width;
        await page.render({ canvasContext: ctx, viewport }).promise;
      } catch {
        // ignore
      }
    })();

    return () => {
      cancelled = true;
      if (pdfDoc) pdfDoc.destroy();
    };
  }, [selectedFile, activePage, useScrollAll]);

  // All-pages vertical scroll render
  useEffect(() => {
    if (!selectedFile || !useScrollAll) return;
    let cancelled = false;
    let pdfDoc = null;

    (async () => {
      try {
        const buf = await selectedFile.arrayBuffer();
        pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
        if (cancelled) return;
        setNumPages(pdfDoc.numPages);
        for (let p = 1; p <= pdfDoc.numPages; p++) {
          if (cancelled) return;
          const page = await pdfDoc.getPage(p);
          const viewport = page.getViewport({ scale: 1.0 });
          const canvas = multiCanvasRefs.current[p];
          if (!canvas || cancelled) continue;
          const ctx = canvas.getContext('2d');
          canvas.height = viewport.height;
          canvas.width = viewport.width;
          await page.render({ canvasContext: ctx, viewport }).promise;
        }
      } catch {
        // ignore
      }
    })();

    return () => {
      cancelled = true;
      if (pdfDoc) pdfDoc.destroy();
    };
  }, [selectedFile, useScrollAll, numPages]);

  const getRecordsForPage = (pageNum) =>
    records.filter((r) => {
      if (r.page_number !== pageNum || r.row_bbox?.length !== 4) return false;
      if (files.length > 1 && selectedFile && r.source_file) {
        return r.source_file === selectedFile.name;
      }
      return true;
    });

  const renderGlitterOverlays = (pageNum) => {
    if (isScanning || !glitterOn) return null;
    return getRecordsForPage(pageNum).map((rec) => {
      const [x1, y1, x2, y2] = rec.row_bbox;
      return (
        <div
          key={rec.record_id}
          title={`#${rec.serial_number} ${rec.employee_name} | In: ${rec.in_time} | Out: ${rec.out_time}`}
          className={`pointer-events-none absolute border-b ${
            rec.matching_status === 'unmatched'
              ? 'glitter-overlay-row-red border-rose-500/60'
              : 'glitter-overlay-row border-amber-400/40'
          }`}
          style={{
            left: `${x1 * 100}%`,
            top: `${y1 * 100}%`,
            width: `${(x2 - x1) * 100}%`,
            height: `${(y2 - y1) * 100}%`,
          }}
        />
      );
    });
  };

  return (
    <div className="space-y-3">
      {isScanning ? (
        <div
          className={`rounded-xl border p-3 ${
            dark
              ? 'border-cyan-500/30 bg-slate-900/80 shadow-inner shadow-cyan-950/30'
              : 'border-cyan-200 bg-cyan-50/60'
          }`}
        >
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan-400" />
              <span className={`truncate text-xs font-medium ${dark ? 'text-slate-200' : 'text-slate-800'}`}>
                {statusMessage || `Scanning page ${activePage}/${numPages}...`}
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                  dark ? 'bg-slate-800 text-slate-400' : 'bg-white text-slate-500'
                }`}
              >
                {elapsedSec}s
              </span>
              <span className="rounded-full bg-cyan-500/15 px-2 py-0.5 text-xs font-bold text-cyan-400">
                {progressPercent}%
              </span>
            </div>
          </div>
          <div className={`relative h-2.5 w-full overflow-hidden rounded-full ${dark ? 'bg-slate-800' : 'bg-slate-200'}`}>
            <div
              className="h-full rounded-full bg-gradient-to-r from-blue-500 via-cyan-400 to-emerald-400 transition-all duration-300"
              style={{ width: `${Math.max(5, progressPercent)}%` }}
            />
          </div>
          <div className="mt-2 flex items-center justify-between text-[10px]">
            {[
              { label: 'PDF & Grid', min: 5 },
              { label: 'Text & OCR', min: 19 },
              { label: 'Handwriting', min: 23 },
              { label: 'Excel Match', min: 80 },
            ].map((step) => {
              const active = progressPercent >= step.min;
              return (
                <span
                  key={step.label}
                  className={`font-medium transition-colors ${
                    active
                      ? 'text-cyan-400'
                      : dark
                      ? 'text-slate-500'
                      : 'text-slate-400'
                  }`}
                >
                  {active ? '● ' : '○ '}
                  {step.label}
                </span>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setGlitterOn((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                glitterOn
                  ? 'border-amber-400/50 bg-amber-500/20 text-amber-300'
                  : dark
                  ? 'border-slate-700 bg-slate-800 text-slate-300'
                  : 'border-slate-300 bg-white text-slate-700'
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              Glitter: {glitterOn ? 'ON' : 'OFF'}
            </button>
            {numPages > 1 && (
              <button
                type="button"
                onClick={() => setScrollAll((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                  scrollAll
                    ? 'border-cyan-400/50 bg-cyan-500/20 text-cyan-300'
                    : dark
                    ? 'border-slate-700 bg-slate-800 text-slate-300'
                    : 'border-slate-300 bg-white text-slate-700'
                }`}
              >
                <Layers className="h-3.5 w-3.5" />
                {scrollAll ? `All Pages (${numPages})` : 'Single Page'}
              </button>
            )}
          </div>

          {numPages > 1 && useScrollAll && (
            <div className={`flex items-center gap-2 text-xs ${dark ? 'text-slate-300' : 'text-slate-600'}`}>
              <span>Jump:</span>
              <select
                value={viewPage}
                onChange={(e) => {
                  const p = Number(e.target.value);
                  setViewPage(p);
                  pageBoxRefs.current[p]?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }}
                className={`rounded border px-2 py-0.5 ${
                  dark ? 'border-slate-700 bg-slate-800 text-slate-200' : 'border-slate-300 bg-white'
                }`}
              >
                {Array.from({ length: numPages }, (_, i) => i + 1).map((p) => (
                  <option key={p} value={p}>
                    Page {p} / {numPages}
                  </option>
                ))}
              </select>
            </div>
          )}

          {numPages > 1 && !useScrollAll && (
            <div className={`flex items-center gap-2 text-xs ${dark ? 'text-slate-300' : 'text-slate-600'}`}>
              <button
                type="button"
                onClick={() => setViewPage((p) => Math.max(1, p - 1))}
                disabled={viewPage <= 1}
                className={`rounded border px-2 py-0.5 disabled:opacity-40 ${
                  dark ? 'border-slate-700 bg-slate-800' : 'border-slate-300 bg-white'
                }`}
              >
                Prev
              </button>
              <span>
                Page {viewPage} / {numPages}
              </span>
              <button
                type="button"
                onClick={() => setViewPage((p) => Math.min(numPages, p + 1))}
                disabled={viewPage >= numPages}
                className={`rounded border px-2 py-0.5 disabled:opacity-40 ${
                  dark ? 'border-slate-700 bg-slate-800' : 'border-slate-300 bg-white'
                }`}
              >
                Next
              </button>
            </div>
          )}
        </div>
      )}

      {/* PDF Canvas with Laser Beam OR Glitter Row Highlights */}
      <div
        className={`relative mx-auto max-h-[460px] overflow-auto rounded-lg border ${
          dark ? 'border-slate-700 bg-slate-950' : 'border-slate-300 bg-slate-100'
        }`}
      >
        {useScrollAll ? (
          <div className="space-y-4 p-2">
            {Array.from({ length: numPages }, (_, idx) => idx + 1).map((pageNum) => (
              <div
                key={pageNum}
                ref={(el) => {
                  pageBoxRefs.current[pageNum] = el;
                }}
                className="relative mx-auto w-fit"
              >
                <div className="mb-1 text-[11px] font-medium text-slate-400">
                  Page {pageNum} / {numPages}
                </div>
                <div className="relative">
                  <canvas
                    ref={(el) => {
                      multiCanvasRefs.current[pageNum] = el;
                    }}
                    className="block max-w-full"
                  />
                  {renderGlitterOverlays(pageNum)}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="relative mx-auto w-fit">
            <canvas ref={canvasRef} className="block max-w-full" />

            {/* Green Laser Beam during active OCR */}
            {isScanning && (
              <div className="laser-beam-green pointer-events-none absolute left-0 right-0 z-10">
                <div className="h-8 w-full bg-gradient-to-b from-transparent to-emerald-400/35" />
                <div className="h-[3px] w-full bg-emerald-400 shadow-[0_0_16px_4px_rgba(52,211,153,0.9)]" />
                <div className="h-6 w-full bg-gradient-to-b from-emerald-400/25 to-transparent" />
              </div>
            )}

            {renderGlitterOverlays(activePage)}
          </div>
        )}
      </div>
    </div>
  );
}
