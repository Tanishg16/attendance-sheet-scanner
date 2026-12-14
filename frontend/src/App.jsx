import { useEffect, useState } from 'react';
import {
  Columns2,
  FileSpreadsheet,
  Loader2,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  QrCode,
  ScanLine,
  ScrollText,
  Sun,
} from 'lucide-react';
import ScannerWorkspace from './pages/ScannerWorkspace';
import MobileScanner from './pages/MobileScanner';
import LogsPanel from './components/LogsPanel';
import { initDesktopApi, isDesktopApp } from './services/api';

export default function App() {
  const desktopMode = isDesktopApp();
  const [dark, setDark] = useState(true);
  const [copied, setCopied] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [viewMode, setViewMode] = useState('split'); // 'split' | 'excel' | 'scanner'
  const [backendReady, setBackendReady] = useState(!desktopMode);
  const [backendError, setBackendError] = useState('');

  useEffect(() => {
    if (!desktopMode) return;
    let active = true;
    initDesktopApi()
      .then(() => {
        if (active) setBackendReady(true);
      })
      .catch((err) => {
        if (active) setBackendError(err?.message || String(err));
      });
    return () => {
      active = false;
    };
  }, [desktopMode]);

  if (!backendReady) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-[#0b1220] px-6 text-slate-100">
        {backendError ? (
          <div className="max-w-md rounded-xl border border-rose-500/40 bg-rose-500/10 p-5 text-center">
            <h2 className="text-sm font-semibold text-rose-300">Local OCR Backend Failed to Start</h2>
            <p className="mt-2 text-xs text-slate-300">{backendError}</p>
            <button
              type="button"
              onClick={() => {
                setBackendError('');
                initDesktopApi()
                  .then(() => setBackendReady(true))
                  .catch((err) => setBackendError(err?.message || String(err)));
              }}
              className="mt-4 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              Retry
            </button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 text-center">
            <Loader2 className="h-8 w-8 animate-spin text-cyan-400" />
            <div className="text-sm font-semibold">Starting Local PaddleOCR Engine...</div>
            <p className="text-xs text-slate-400">Everything runs offline on your computer.</p>
          </div>
        )}
      </div>
    );
  }

  // Isolated public mobile scanner route (/scan)
  if (window.location.pathname.startsWith('/scan')) {
    return <MobileScanner />;
  }

  const shareUrl = `${window.location.origin}/scan`;

  const copyScanLink = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      window.open('/scan', '_blank');
    }
  };

  const navItems = [
    { id: 'split', label: 'Split View', icon: Columns2 },
    { id: 'excel', label: 'Full Excel', icon: FileSpreadsheet },
    { id: 'scanner', label: 'Full Scanner', icon: ScanLine },
    { id: 'logs', label: 'Logs (8h)', icon: ScrollText },
  ];

  return (
    <div
      className={`flex min-h-screen transition-colors ${
        dark ? 'bg-[#0b1220] text-slate-100' : 'bg-slate-50 text-slate-900'
      }`}
    >
      {/* Left Sidebar (replaces top header to maximize vertical workspace) */}
      <aside
        className={`sticky top-0 flex h-screen shrink-0 flex-col justify-between border-r transition-all duration-200 ${
          sidebarOpen ? 'w-56' : 'w-14'
        } ${dark ? 'border-slate-800 bg-[#0f172a]' : 'border-slate-200 bg-white'}`}
      >
        <div className="space-y-4 p-2.5">
          {/* Brand + Collapse Toggle */}
          <div className="flex items-center justify-between gap-2 px-1 pt-1">
            {sidebarOpen && (
              <div className="min-w-0">
                <h1 className="truncate text-sm font-bold leading-tight">Eduquity</h1>
                <p className={`truncate text-[10px] ${dark ? 'text-slate-400' : 'text-slate-500'}`}>
                  Attendance Scanner
                </p>
              </div>
            )}
            <button
              type="button"
              onClick={() => setSidebarOpen((v) => !v)}
              title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              className={`rounded-lg p-1.5 transition ${
                dark ? 'text-slate-400 hover:bg-slate-800 hover:text-slate-200' : 'text-slate-500 hover:bg-slate-100'
              }`}
            >
              {sidebarOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
            </button>
          </div>

          {/* Workspace View Mode Switcher */}
          <div className="space-y-1">
            {sidebarOpen && (
              <div className={`px-1.5 text-[10px] font-semibold uppercase tracking-wider ${dark ? 'text-slate-500' : 'text-slate-400'}`}>
                Workspace View
              </div>
            )}
            {navItems.map(({ id, label, icon: Icon }) => {
              const active = viewMode === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setViewMode(id)}
                  title={label}
                  className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    active
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : dark
                      ? 'text-slate-300 hover:bg-slate-800'
                      : 'text-slate-700 hover:bg-slate-100'
                  } ${sidebarOpen ? '' : 'justify-center px-0'}`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {sidebarOpen && <span className="truncate">{label}</span>}
                </button>
              );
            })}
          </div>
        </div>

        {/* Bottom Actions: Mobile Scan Link & Theme */}
        <div className="space-y-1.5 border-t p-2.5 border-slate-800/60">
          {!desktopMode && (
            <button
              type="button"
              onClick={copyScanLink}
              title={shareUrl}
              className={`flex w-full items-center gap-2.5 rounded-lg border px-2.5 py-2 text-xs font-medium transition ${
                dark
                  ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-300 hover:bg-cyan-500/25'
                  : 'border-cyan-600/30 bg-cyan-50 text-cyan-700 hover:bg-cyan-100'
              } ${sidebarOpen ? '' : 'justify-center px-0'}`}
            >
              <QrCode className="h-4 w-4 shrink-0" />
              {sidebarOpen && <span className="truncate">{copied ? 'Copied /scan Link!' : 'Mobile Scan (/scan)'}</span>}
            </button>
          )}
          <button
            type="button"
            onClick={() => setDark((d) => !d)}
            title="Toggle theme"
            className={`flex w-full items-center gap-2.5 rounded-lg border px-2.5 py-2 text-xs font-medium transition ${
              dark
                ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700'
                : 'border-slate-200 bg-slate-100 text-slate-700 hover:bg-slate-200'
            } ${sidebarOpen ? '' : 'justify-center px-0'}`}
          >
            {dark ? <Sun className="h-4 w-4 shrink-0 text-amber-400" /> : <Moon className="h-4 w-4 shrink-0 text-slate-600" />}
            {sidebarOpen && <span className="truncate">{dark ? 'Light Theme' : 'Dark Theme'}</span>}
          </button>
        </div>
      </aside>

      {/* Full-Screen Main Workspace */}
      <main className="min-w-0 flex-1 p-3 lg:p-4">
        <div className={viewMode === 'logs' ? 'hidden' : ''}>
          <ScannerWorkspace dark={dark} viewMode={viewMode} onViewModeChange={setViewMode} />
        </div>
        {viewMode === 'logs' && <LogsPanel dark={dark} />}
      </main>
    </div>
  );
}
