import { useEffect, useState } from 'react';
import { RefreshCw, ScrollText, Search } from 'lucide-react';
import { getActivityLogs } from '../services/api';

const LEVEL_STYLES = {
  success: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400',
  error: 'border-rose-500/40 bg-rose-500/15 text-rose-400',
  warning: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  info: 'border-cyan-500/40 bg-cyan-500/15 text-cyan-300',
};

export default function LogsPanel({ dark = true }) {
  const [logs, setLogs] = useState([]);
  const [hours, setHours] = useState(8);
  const [levelFilter, setLevelFilter] = useState('');
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);

  const loadLogs = async () => {
    setLoading(true);
    try {
      const res = await getActivityLogs(hours, levelFilter);
      setLogs(res?.logs || []);
    } catch {
      // keep existing logs on transient error
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadLogs();
    const id = setInterval(loadLogs, 15000);
    return () => clearInterval(id);
  }, [hours, levelFilter]);

  const filtered = logs.filter((l) => {
    if (!query.trim()) return true;
    const q = query.toLowerCase();
    return (
      l.message.toLowerCase().includes(q) ||
      l.source.toLowerCase().includes(q) ||
      (l.job_id || '').toLowerCase().includes(q) ||
      (l.details || '').toLowerCase().includes(q)
    );
  });

  const panelCls = dark
    ? 'border-slate-800 bg-[#141e30] text-slate-100'
    : 'border-slate-200 bg-white text-slate-900';

  return (
    <div className={`flex h-[calc(100vh-2rem)] flex-col rounded-xl border p-4 shadow-sm ${panelCls}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ScrollText className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-semibold">Activity Logs (Last {hours} Hours)</h2>
          <span
            className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
              dark ? 'border-slate-700 bg-slate-800 text-slate-300' : 'border-slate-200 bg-slate-100 text-slate-600'
            }`}
          >
            {filtered.length} entries
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search logs..."
              className={`rounded-lg border py-1 pl-7 pr-2.5 text-xs outline-none ${
                dark ? 'border-slate-700 bg-slate-900 text-slate-100' : 'border-slate-300 bg-slate-50 text-slate-900'
              }`}
            />
          </div>

          <select
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
            className={`rounded-lg border px-2 py-1 text-xs ${
              dark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-300 bg-white text-slate-800'
            }`}
          >
            <option value={7}>Last 7 hours</option>
            <option value={8}>Last 8 hours</option>
            <option value={12}>Last 12 hours</option>
          </select>

          <select
            value={levelFilter}
            onChange={(e) => setLevelFilter(e.target.value)}
            className={`rounded-lg border px-2 py-1 text-xs ${
              dark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-300 bg-white text-slate-800'
            }`}
          >
            <option value="">All Levels</option>
            <option value="info">Info</option>
            <option value="success">Success</option>
            <option value="error">Error</option>
          </select>

          <button
            type="button"
            onClick={loadLogs}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium ${
              dark ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700' : 'border-slate-300 bg-slate-100 text-slate-700'
            }`}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto rounded-lg border border-slate-800/70">
        {filtered.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-slate-400">
            No logs recorded in the last {hours} hours yet.
          </div>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead className={`sticky top-0 ${dark ? 'bg-slate-900 text-slate-400' : 'bg-slate-100 text-slate-600'}`}>
              <tr>
                <th className="px-3 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Level</th>
                <th className="px-3 py-2 font-medium">Source</th>
                <th className="px-3 py-2 font-medium">Job</th>
                <th className="px-3 py-2 font-medium">Message</th>
                <th className="px-3 py-2 font-medium">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/50">
              {filtered.map((log) => (
                <tr key={log.id} className={dark ? 'hover:bg-slate-800/40' : 'hover:bg-slate-50'}>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-400">
                    {log.timestamp}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        LEVEL_STYLES[log.level] || LEVEL_STYLES.info
                      }`}
                    >
                      {log.level}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px]">{log.source}</td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-400">
                    {log.job_id || '—'}
                  </td>
                  <td className="px-3 py-2">{log.message}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-400">{log.details || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
