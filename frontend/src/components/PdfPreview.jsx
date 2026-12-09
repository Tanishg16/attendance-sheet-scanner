import { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

export default function PdfPreview({ file }) {
  const canvasRef = useRef(null);
  const [pageNum, setPageNum] = useState(1);
  const [numPages, setNumPages] = useState(0);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!file) return;
    let cancelled = false;
    let pdfDoc = null;

    (async () => {
      try {
        setError('');
        const buf = await file.arrayBuffer();
        pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
        if (cancelled) return;
        setNumPages(pdfDoc.numPages);
        const page = await pdfDoc.getPage(Math.min(pageNum, pdfDoc.numPages));
        const viewport = page.getViewport({ scale: 0.75 });
        const canvas = canvasRef.current;
        if (!canvas || cancelled) return;
        const ctx = canvas.getContext('2d');
        canvas.height = viewport.height;
        canvas.width = viewport.width;
        await page.render({ canvasContext: ctx, viewport }).promise;
      } catch (err) {
        if (!cancelled) setError('Preview unavailable for this PDF.');
      }
    })();

    return () => {
      cancelled = true;
      if (pdfDoc) pdfDoc.destroy();
    };
  }, [file, pageNum]);

  if (!file) return null;

  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
      <div className="mb-2 flex items-center justify-between text-xs text-slate-600">
        <span className="font-medium">PDF Preview: {file.name}</span>
        {numPages > 1 && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPageNum((p) => Math.max(1, p - 1))}
              disabled={pageNum <= 1}
              className="rounded border border-slate-300 bg-white px-2 py-0.5 disabled:opacity-40"
            >
              Prev
            </button>
            <span>
              Page {pageNum} / {numPages}
            </span>
            <button
              type="button"
              onClick={() => setPageNum((p) => Math.min(numPages, p + 1))}
              disabled={pageNum >= numPages}
              className="rounded border border-slate-300 bg-white px-2 py-0.5 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        )}
      </div>
      {error ? (
        <p className="text-xs text-rose-600">{error}</p>
      ) : (
        <div className="max-h-72 overflow-auto rounded border border-slate-200 bg-white p-1">
          <canvas ref={canvasRef} className="mx-auto block" />
        </div>
      )}
    </div>
  );
}
