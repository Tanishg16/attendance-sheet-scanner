import { useRef, useState } from 'react';

export default function CornerEditor({ imageUrl, corners, onChange, confident }) {
  const containerRef = useRef(null);
  const [draggingIdx, setDraggingIdx] = useState(null);

  const updateCornerFromEvent = (clientX, clientY, idx) => {
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const x = Math.min(0.99, Math.max(0.01, (clientX - rect.left) / rect.width));
    const y = Math.min(0.99, Math.max(0.01, (clientY - rect.top) / rect.height));
    const next = corners.map((c, i) => (i === idx ? [Number(x.toFixed(4)), Number(y.toFixed(4))] : c));
    onChange(next);
  };

  const handlePointerMove = (e) => {
    if (draggingIdx === null) return;
    e.preventDefault();
    updateCornerFromEvent(e.clientX, e.clientY, draggingIdx);
  };

  const handlePointerUp = () => {
    setDraggingIdx(null);
  };

  const pointsAttr = corners.map((c) => `${c[0] * 100},${c[1] * 100}`).join(' ');

  return (
    <div className="space-y-2">
      {!confident && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs text-amber-300">
          Auto-edge detection uncertain — drag the 4 corner handles to fit the document.
        </div>
      )}
      <div
        ref={containerRef}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
        className="relative mx-auto w-fit touch-none select-none overflow-hidden rounded-xl border border-slate-700 bg-black"
      >
        <img src={imageUrl} alt="Captured document" className="block max-h-[60vh] w-auto select-none" draggable={false} />

        {/* Polygon boundary overlay */}
        <svg
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full"
        >
          <polygon
            points={pointsAttr}
            fill="rgba(34, 211, 238, 0.14)"
            stroke="#22d3ee"
            strokeWidth="0.8"
          />
        </svg>

        {/* 4 Draggable Corner Handles */}
        {corners.map((c, idx) => (
          <div
            key={idx}
            onPointerDown={(e) => {
              e.preventDefault();
              e.currentTarget.setPointerCapture(e.pointerId);
              setDraggingIdx(idx);
            }}
            style={{ left: `${c[0] * 100}%`, top: `${c[1] * 100}%` }}
            className="absolute -ml-4 -mt-4 flex h-8 w-8 cursor-grab items-center justify-center rounded-full border-2 border-white bg-cyan-500/80 shadow-lg active:cursor-grabbing active:scale-110"
          >
            <div className="h-2 w-2 rounded-full bg-white" />
          </div>
        ))}
      </div>
    </div>
  );
}
