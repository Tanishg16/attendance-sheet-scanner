import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  FilePlus2,
  Flashlight,
  RefreshCw,
  RotateCw,
  Sliders,
  Trash2,
  Upload,
} from 'lucide-react';
import CornerEditor from '../components/CornerEditor';
import {
  apiUrl,
  createScanSession,
  detectDocumentCorners,
  downloadFromApi,
  generateScannedPdf,
  processScannedPage,
} from '../services/api';

const FILTERS = [
  { id: 'magic', label: 'Magic Color' },
  { id: 'bw', label: 'B&W Doc' },
  { id: 'grayscale', label: 'Grayscale' },
  { id: 'original', label: 'Original' },
];

export default function MobileScanner() {
  const videoRef = useRef(null);
  const streamRef = useRef(null);

  const [sessionId, setSessionId] = useState(null);
  const [step, setStep] = useState('camera'); // camera | crop | enhance | deck

  // Camera state
  const [cameraError, setCameraError] = useState('');
  const [cameras, setCameras] = useState([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState('');
  const [torchSupported, setTorchSupported] = useState(false);
  const [torchOn, setTorchOn] = useState(false);

  // Current page being scanned/edited
  const [rawInfo, setRawInfo] = useState(null); // { raw_id, raw_url, corners, confident }
  const [corners, setCorners] = useState([[0.05, 0.05], [0.95, 0.05], [0.95, 0.95], [0.05, 0.95]]);
  const [filterMode, setFilterMode] = useState('magic');
  const [brightness, setBrightness] = useState(0);
  const [contrast, setContrast] = useState(1.0);
  const [rotateDeg, setRotateDeg] = useState(0);
  const [processedInfo, setProcessedInfo] = useState(null);
  const [showOriginal, setShowOriginal] = useState(false);
  const [busy, setBusy] = useState(false);

  // Multi-page deck
  const [pages, setPages] = useState([]); // [{ page_id, processed_url, rawInfo, corners, filterMode, ... }]
  const [pdfName, setPdfName] = useState('Scanned_Document.pdf');
  const [pdfResult, setPdfResult] = useState(null);

  // Initialize secure scan session
  useEffect(() => {
    createScanSession()
      .then((res) => setSessionId(res.session_id))
      .catch(() => {});
  }, []);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setTorchOn(false);
    setTorchSupported(false);
  }, []);

  const startCamera = useCallback(
    async (deviceId = '') => {
      stopCamera();
      setCameraError('');
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setCameraError(
          'Camera API unavailable. Please open over HTTPS or use the Upload Image button below.',
        );
        return;
      }
      try {
        const constraints = {
          video: deviceId
            ? { deviceId: { exact: deviceId }, width: { ideal: 1920 }, height: { ideal: 1080 } }
            : { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false,
        };
        const stream = await navigator.mediaDevices.getUserMedia(constraints);
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
        }
        const track = stream.getVideoTracks()[0];
        const caps = track?.getCapabilities ? track.getCapabilities() : {};
        setTorchSupported(Boolean(caps.torch));

        const devs = await navigator.mediaDevices.enumerateDevices();
        const vids = devs.filter((d) => d.kind === 'videoinput');
        setCameras(vids);
        if (!deviceId && track?.getSettings) {
          setSelectedDeviceId(track.getSettings().deviceId || '');
        }
      } catch (err) {
        if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
          setCameraError(
            'Camera permission denied. Please allow camera access in your browser settings or upload an image below.',
          );
        } else {
          setCameraError(
            'Could not access camera on this device. You can upload an existing photo below.',
          );
        }
      }
    },
    [stopCamera],
  );

  useEffect(() => {
    if (step === 'camera') {
      startCamera(selectedDeviceId);
    } else {
      stopCamera();
    }
    return () => stopCamera();
  }, [step, selectedDeviceId, startCamera, stopCamera]);

  const toggleTorch = async () => {
    const track = streamRef.current?.getVideoTracks()?.[0];
    if (!track || !torchSupported) return;
    try {
      const next = !torchOn;
      await track.applyConstraints({ advanced: [{ torch: next }] });
      setTorchOn(next);
    } catch {
      // ignore unsupported runtime torch
    }
  };

  const switchCamera = () => {
    if (cameras.length < 2) return;
    const idx = cameras.findIndex((c) => c.deviceId === selectedDeviceId);
    const nextCam = cameras[(idx + 1) % cameras.length];
    setSelectedDeviceId(nextCam.deviceId);
  };

  const handleImageBlob = async (blobOrFile) => {
    setBusy(true);
    try {
      const res = await detectDocumentCorners(blobOrFile, sessionId);
      setSessionId(res.session_id);
      setRawInfo(res);
      setCorners(res.corners);
      setFilterMode('magic');
      setBrightness(0);
      setContrast(1.0);
      setRotateDeg(0);
      setProcessedInfo(null);
      setStep('crop');
    } catch (err) {
      setCameraError(err.response?.data?.detail || 'Failed to detect document boundaries.');
    } finally {
      setBusy(false);
    }
  };

  const captureFromVideo = () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob(
      (blob) => {
        if (blob) handleImageBlob(new File([blob], 'capture.jpg', { type: 'image/jpeg' }));
      },
      'image/jpeg',
      0.92,
    );
  };

  const runEnhancement = useCallback(
    async (opts = {}) => {
      if (!rawInfo) return;
      setBusy(true);
      try {
        const res = await processScannedPage({
          session_id: rawInfo.session_id,
          raw_id: rawInfo.raw_id,
          corners,
          filter_mode: opts.filterMode ?? filterMode,
          brightness: opts.brightness ?? brightness,
          contrast: opts.contrast ?? contrast,
          rotate_deg: opts.rotateDeg ?? rotateDeg,
          sharpen: true,
        });
        setProcessedInfo(res);
        setStep('enhance');
      } finally {
        setBusy(false);
      }
    },
    [rawInfo, corners, filterMode, brightness, contrast, rotateDeg],
  );

  const saveCurrentPage = () => {
    if (!processedInfo) return;
    setPages((prev) => [
      ...prev,
      {
        ...processedInfo,
        rawInfo,
        corners,
        filterMode,
        brightness,
        contrast,
        rotateDeg,
      },
    ]);
    setPdfResult(null);
    setStep('deck');
  };

  const movePage = (idx, dir) => {
    const target = idx + dir;
    if (target < 0 || target >= pages.length) return;
    const next = [...pages];
    [next[idx], next[target]] = [next[target], next[idx]];
    setPages(next);
    setPdfResult(null);
  };

  const deletePage = (idx) => {
    setPages((prev) => prev.filter((_, i) => i !== idx));
    setPdfResult(null);
  };

  const handleGeneratePdf = async () => {
    if (!pages.length || !sessionId) return;
    setBusy(true);
    try {
      const res = await generateScannedPdf({
        session_id: sessionId,
        page_ids: pages.map((p) => p.page_id),
        filename: pdfName || 'Scanned_Document.pdf',
      });
      setPdfResult(res);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0b1220] text-slate-100">
      <header className="border-b border-slate-800 bg-[#0f172a] px-4 py-3">
        <div className="mx-auto flex max-w-2xl items-center justify-between">
          <div>
            <h1 className="text-base font-bold text-white">AI Document Scanner</h1>
            <p className="text-[11px] text-slate-400">Scan, crop, enhance &amp; export multi-page PDF</p>
          </div>
          {pages.length > 0 && step !== 'deck' && (
            <button
              type="button"
              onClick={() => setStep('deck')}
              className="rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1 text-xs font-semibold text-cyan-300"
            >
              Pages ({pages.length})
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-2xl p-4">
        {/* STEP 1: CAMERA */}
        {step === 'camera' && (
          <div className="space-y-4">
            <div className="relative overflow-hidden rounded-2xl border border-slate-800 bg-black">
              {cameraError ? (
                <div className="flex min-h-[340px] flex-col items-center justify-center p-6 text-center">
                  <Camera className="mb-3 h-10 w-10 text-slate-500" />
                  <p className="text-sm text-amber-300">{cameraError}</p>
                </div>
              ) : (
                <video
                  ref={videoRef}
                  autoPlay
                  playsInline
                  muted
                  className="max-h-[65vh] w-full object-cover"
                />
              )}

              {/* Top camera controls */}
              {!cameraError && (
                <div className="absolute right-3 top-3 flex gap-2">
                  {torchSupported && (
                    <button
                      type="button"
                      onClick={toggleTorch}
                      className={`rounded-full p-2.5 backdrop-blur ${
                        torchOn ? 'bg-amber-500 text-black' : 'bg-black/50 text-white'
                      }`}
                    >
                      <Flashlight className="h-5 w-5" />
                    </button>
                  )}
                  {cameras.length > 1 && (
                    <button
                      type="button"
                      onClick={switchCamera}
                      className="rounded-full bg-black/50 p-2.5 text-white backdrop-blur"
                    >
                      <RefreshCw className="h-5 w-5" />
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-center gap-4">
              {!cameraError && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={captureFromVideo}
                  className="flex h-16 w-16 items-center justify-center rounded-full border-4 border-white bg-cyan-500 text-slate-950 shadow-lg transition active:scale-95 disabled:opacity-50"
                >
                  <Camera className="h-7 w-7" />
                </button>
              )}

              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-700 bg-slate-800 px-4 py-3 text-xs font-semibold text-slate-200 hover:bg-slate-700">
                <Upload className="h-4 w-4 text-cyan-400" />
                {busy ? 'Detecting Edges...' : 'Upload Photo'}
                <input
                  type="file"
                  accept="image/*"
                  capture="environment"
                  onChange={(e) => e.target.files?.[0] && handleImageBlob(e.target.files[0])}
                  className="hidden"
                />
              </label>
            </div>
          </div>
        )}

        {/* STEP 2: 4-CORNER CROP */}
        {step === 'crop' && rawInfo && (
          <div className="space-y-4">
            <CornerEditor
              imageUrl={apiUrl(rawInfo.raw_url)}
              corners={corners}
              onChange={setCorners}
              confident={rawInfo.confident}
            />
            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setStep('camera')}
                className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2.5 text-xs font-semibold text-slate-200"
              >
                Retake
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => runEnhancement()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-5 py-2.5 text-xs font-bold text-slate-950 disabled:opacity-50"
              >
                <Check className="h-4 w-4" />
                {busy ? 'Processing...' : 'Crop & Enhance'}
              </button>
            </div>
          </div>
        )}

        {/* STEP 3: ENHANCE & FILTERS */}
        {step === 'enhance' && processedInfo && (
          <div className="space-y-4">
            <div className="relative overflow-hidden rounded-xl border border-slate-700 bg-black p-2">
              <img
                src={apiUrl(showOriginal ? rawInfo.raw_url : `${processedInfo.processed_url}?t=${processedInfo.page_id}`)}
                alt="Enhanced document"
                className="mx-auto max-h-[52vh] w-auto rounded"
              />
              <button
                type="button"
                onClick={() => setShowOriginal((v) => !v)}
                className="absolute right-3 top-3 rounded-lg bg-black/70 px-2.5 py-1 text-[11px] font-medium text-white backdrop-blur"
              >
                {showOriginal ? 'Viewing Original' : 'Compare Original'}
              </button>
            </div>

            {/* Filter Pills */}
            <div className="grid grid-cols-4 gap-2">
              {FILTERS.map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => {
                    setFilterMode(f.id);
                    runEnhancement({ filterMode: f.id });
                  }}
                  className={`rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                    filterMode === f.id
                      ? 'border-cyan-400 bg-cyan-500/20 text-cyan-300'
                      : 'border-slate-700 bg-slate-800 text-slate-300'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>

            {/* Brightness / Contrast / Rotate */}
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-slate-300">
                  <Sliders className="h-3.5 w-3.5 text-cyan-400" />
                  Adjustments
                </span>
                <button
                  type="button"
                  onClick={() => {
                    const nextRot = (rotateDeg + 90) % 360;
                    setRotateDeg(nextRot);
                    runEnhancement({ rotateDeg: nextRot });
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200"
                >
                  <RotateCw className="h-3.5 w-3.5" />
                  Rotate 90°
                </button>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="text-[11px] text-slate-400">Brightness ({brightness})</label>
                  <input
                    type="range"
                    min="-60"
                    max="60"
                    value={brightness}
                    onChange={(e) => setBrightness(Number(e.target.value))}
                    onMouseUp={() => runEnhancement()}
                    onTouchEnd={() => runEnhancement()}
                    className="w-full"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Contrast ({contrast.toFixed(1)}x)</label>
                  <input
                    type="range"
                    min="0.6"
                    max="1.8"
                    step="0.1"
                    value={contrast}
                    onChange={(e) => setContrast(Number(e.target.value))}
                    onMouseUp={() => runEnhancement()}
                    onTouchEnd={() => runEnhancement()}
                    className="w-full"
                  />
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setStep('crop')}
                className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2.5 text-xs font-semibold text-slate-200"
              >
                Adjust Corners
              </button>
              <button
                type="button"
                onClick={saveCurrentPage}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-5 py-2.5 text-xs font-bold text-slate-950"
              >
                <Check className="h-4 w-4" />
                Save Page
              </button>
            </div>
          </div>
        )}

        {/* STEP 4: MULTI-PAGE DECK & PDF DOWNLOAD */}
        {step === 'deck' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">Scanned Pages ({pages.length})</h2>
              <button
                type="button"
                onClick={() => setStep('camera')}
                className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-3.5 py-2 text-xs font-bold text-slate-950"
              >
                <FilePlus2 className="h-4 w-4" />
                Add Page
              </button>
            </div>

            {pages.length === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900 p-8 text-center text-xs text-slate-400">
                No pages scanned yet. Tap "Add Page" to capture a document.
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {pages.map((p, idx) => (
                  <div key={p.page_id} className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900 p-2">
                    <img
                      src={apiUrl(p.processed_url)}
                      alt={`Page ${idx + 1}`}
                      className="h-40 w-full rounded object-contain bg-black"
                    />
                    <div className="mt-2 flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-300">Page {idx + 1}</span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => movePage(idx, -1)}
                          className="rounded p-1 text-slate-400 hover:bg-slate-800 disabled:opacity-30"
                        >
                          <ChevronLeft className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          disabled={idx === pages.length - 1}
                          onClick={() => movePage(idx, 1)}
                          className="rounded p-1 text-slate-400 hover:bg-slate-800 disabled:opacity-30"
                        >
                          <ChevronRight className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => deletePage(idx)}
                          className="rounded p-1 text-rose-400 hover:bg-rose-500/15"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {pages.length > 0 && (
              <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
                <div>
                  <label className="block text-xs text-slate-400">Output PDF Filename</label>
                  <input
                    type="text"
                    value={pdfName}
                    onChange={(e) => setPdfName(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs text-white"
                  />
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleGeneratePdf}
                  className="w-full rounded-xl bg-emerald-500 py-3 text-xs font-bold text-slate-950 disabled:opacity-50"
                >
                  {busy ? 'Generating PDF...' : `Generate Single PDF (${pages.length} Pages)`}
                </button>

                {pdfResult && (
                  <a
                    href={apiUrl(pdfResult.download_url)}
                    download={pdfResult.filename}
                    onClick={(e) => {
                      e.preventDefault();
                      downloadFromApi(pdfResult.download_url, pdfResult.filename).catch(() => {});
                    }}
                    className="flex w-full items-center justify-center gap-2 rounded-xl border border-cyan-400/50 bg-cyan-500/20 py-3 text-xs font-bold text-cyan-200"
                  >
                    <Download className="h-4 w-4" />
                    Download {pdfResult.filename} ({Math.round(pdfResult.size_bytes / 1024)} KB)
                  </a>
                )}
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
