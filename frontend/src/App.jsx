import { useState } from 'react';
import { Moon, Sun } from 'lucide-react';
import ScannerWorkspace from './pages/ScannerWorkspace';

export default function App() {
  const [dark, setDark] = useState(true);

  return (
    <div className={`min-h-screen transition-colors ${dark ? 'bg-[#0b1220] text-slate-100' : 'bg-slate-50 text-slate-900'}`}>
      <header className={`border-b ${dark ? 'border-slate-800 bg-[#0f172a]' : 'border-slate-200 bg-white'}`}>
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <h1 className="text-lg font-bold">Eduquity Attendance Scanner</h1>
            <p className={`text-xs ${dark ? 'text-slate-400' : 'text-slate-500'}`}>
              Local-First OCR · Scans filled PDF attendance sheets, detects In/Out &amp; Signature, and exports to Master Excel.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setDark((d) => !d)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              dark
                ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700'
                : 'border-slate-200 bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            {dark ? <Sun className="h-3.5 w-3.5 text-amber-400" /> : <Moon className="h-3.5 w-3.5 text-slate-600" />}
            Theme
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-6">
        <ScannerWorkspace dark={dark} />
      </main>
    </div>
  );
}
