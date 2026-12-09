import { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
import { ScanLine, Sparkles } from 'lucide-react';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

export default function LivePdfScanner({ files = [], currentPage = 1, totalPages = 1, isScanning = true }) {
  const canvasRef = useRef(null);
  const [renderedPage, setRenderedPage] = useState(1);

  useEffect(() => {
    if (!files.length) return;
    let cancelled = false;
    let pdfDoc = null;

    (async () => {
      try {
        // Pick first file (or map global page across multiple files if needed)
        const file = files[0];
        const buf = await file.arrayBuffer();
        pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
        if (cancelled) return;
        const targetPage = Math.min(Math.max(1, currentPage), pdfDoc.numPages);
        setRenderedPage(targetPage);
        const page = await pdfDoc.getPage(targetPage);
        const viewport = page.getViewport({ scale: 0.72 });
        const canvas = canvasRef.current;
        if (!canvas || cancelled) return;
        const ctx = canvas.getContext('2d');
        canvas.height = viewport.height;
        canvas.width = viewport.width;
        await page.render({ canvasContext: ctx, viewport }).promise;
      } catch {
        // ignore preview errors
      }
    })();

    return () => {
      cancelled = true;
      if (pdfDoc) pdfDoc.destroy();
    };
  }, [files, currentPage]);

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-slate-950 p-3 shadow-lg">
      <div className="mb-2 flex items-center justify-between text-xs text-slate-300">
        <span className="inline-flex items-center gap-1.5 font-medium text-cyan-300">
          <ScanLine className="h-4 w-4 animate-pulse" />
          Live Laser Scanner — Page {renderedPage} of {totalPages}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[11px] font-medium text-cyan-300">
          <Sparkles className="h-3 w-3" />
          {isScanning ? 'Scanning Grid & Handwriting' : 'Scan Complete'}
        </span>
      </div>

      <div className="relative mx-auto max-h-[460px] overflow-hidden rounded-lg border border-slate-700 bg-white">
        {files.length > 0 ? (
          <canvas ref={canvasRef} className="mx-auto block w-full object-contain" />
        ) : (
          <div className="flex h-80 items-center justify-center bg-slate-900 text-xs text-slate-400">
            Scanning PDF document...
          </div>
        )}

        {/* Subtle cyber grid overlay */}
        {isScanning && (
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              backgroundImage:
                'linear-gradient(to bottom, rgba(6,182,212,0.06) 1px, transparent 1px)',
              backgroundSize: '100% 24px',
            }}
          />
        )}

        {/* Live Laser Sweeping Beam */}
        {isScanning && (
          <div className="laser-beam pointer-events-none absolute left-0 right-0 z-10">
            <div className="h-12 w-full bg-gradient-to-b from-transparent via-cyan-400/20 to-cyan-400/45" />
            <div className="h-[3px] w-full bg-gradient-to-r from-indigo-400 via-cyan-300 to-emerald-400 shadow-[0_0_18px_4px_rgba(34,211,238,0.85)]" />
            <div className="h-6 w-full bg-gradient-to-b from-cyan-400/25 to-transparent" />
          </div>
        )}
      </div>
    </div>
  );
}
