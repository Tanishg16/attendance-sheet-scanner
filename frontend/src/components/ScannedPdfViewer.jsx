import { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
import { Sparkles } from 'lucide-react';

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
  const [viewPage, setViewPage] = useState(1);
  const [numPages, setNumPages] = useState(totalPages || 1);
  const [glitterOn, setGlitterOn] = useState(true);

  const selectedFile = files[activeFileIndex] || files[0];
  const localScanPage = Math.max(1, currentPage - activeFilePageOffset);
  const activePage = isScanning ? localScanPage : viewPage;

  useEffect(() => {
    setViewPage(1);
  }, [activeFileIndex, files]);

  useEffect(() => {
    if (!selectedFile) return;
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
  }, [selectedFile, activePage]);

  const pageRecords = records.filter((r) => {
    if (r.page_number !== activePage || r.row_bbox?.length !== 4) return false;
    if (files.length > 1 && selectedFile && r.source_file) {
      return r.source_file === selectedFile.name;
    }
    return true;
  });

  return (
    <div className="space-y-3">
      {isScanning ? (
        <div>
          <div className="mb-1.5 flex items-center justify-between text-xs">
            <span className={dark ? 'text-slate-300' : 'text-slate-700'}>
              {statusMessage || `Scanning page ${activePage}/${numPages} with PaddleOCR...`}
            </span>
            <span className="font-semibold text-cyan-400">{progressPercent}%</span>
          </div>
          <div className={`h-2 w-full overflow-hidden rounded-full ${dark ? 'bg-slate-800' : 'bg-slate-200'}`}>
            <div
              className="h-full bg-gradient-to-r from-blue-500 via-cyan-400 to-emerald-400 transition-all duration-300"
              style={{ width: `${Math.max(5, progressPercent)}%` }}
            />
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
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
          </div>
          {numPages > 1 && (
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
        className={`relative mx-auto max-h-[380px] overflow-auto rounded-lg border ${
          dark ? 'border-slate-700 bg-slate-950' : 'border-slate-300 bg-slate-100'
        }`}
      >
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

          {/* Golden/Green Glitter Row Overlays after scan */}
          {!isScanning &&
            glitterOn &&
            pageRecords.map((rec) => {
              const [x1, y1, x2, y2] = rec.row_bbox;
              return (
                <div
                  key={rec.record_id}
                  title={`#${rec.serial_number} ${rec.employee_name} | In: ${rec.in_time} | Out: ${rec.out_time}`}
                  className="glitter-overlay-row pointer-events-none absolute border-b border-amber-400/40"
                  style={{
                    left: `${x1 * 100}%`,
                    top: `${y1 * 100}%`,
                    width: `${(x2 - x1) * 100}%`,
                    height: `${(y2 - y1) * 100}%`,
                  }}
                />
              );
            })}
        </div>
      </div>
    </div>
  );
}
