import { useEffect, useRef, useState } from 'react';
import { FileSpreadsheet, Loader2, Maximize2, Minimize2, Search, X } from 'lucide-react';
import { getMasterExcelWorkbookView } from '../services/api';

function colIndexToLetter(index) {
  let n = index;
  let result = '';
  while (n >= 0) {
    result = String.fromCharCode((n % 26) + 65) + result;
    n = Math.floor(n / 26) - 1;
  }
  return result;
}

function borderCss(side) {
  if (!side) return undefined;
  const width = side.style === 'thick' ? '2px' : side.style === 'medium' ? '1.5px' : '1px';
  const style = side.style === 'dashed' ? 'dashed' : side.style === 'dotted' ? 'dotted' : 'solid';
  return `${width} ${style} ${side.color || '#4b5563'}`;
}

export default function ExcelSheetViewer({
  excelData,
  matchedRowSet,
  updatedOnly = false,
  isCompleted = false,
  refreshTrigger = 0,
  onCellUpdate,
  onExpandedChange,
}) {
  const [workbookView, setWorkbookView] = useState(null);
  const [viewLoading, setViewLoading] = useState(false);
  const [activeSheetName, setActiveSheetName] = useState('');

  const [expanded, setExpanded] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCell, setSelectedCell] = useState(null); // { rowNumber, colIndex }
  const [editingCell, setEditingCell] = useState(null); // { rowNumber, colIndex }
  const [editValue, setEditValue] = useState('');
  const [saving, setSaving] = useState(false);

  const editInputRef = useRef(null);
  const gridContainerRef = useRef(null);

  const loadWorkbookView = async (excelId) => {
    if (!excelId) return;
    setViewLoading(true);
    try {
      const data = await getMasterExcelWorkbookView(excelId);
      setWorkbookView(data);
      setActiveSheetName((prev) => {
        const names = (data?.sheets || []).map((s) => s.name);
        if (prev && names.includes(prev)) return prev;
        if (excelData?.primary_sheet && names.includes(excelData.primary_sheet)) {
          return excelData.primary_sheet;
        }
        return names[0] || '';
      });
    } catch {
      // keep previous view if transient error
    } finally {
      setViewLoading(false);
    }
  };

  useEffect(() => {
    if (!excelData?.excel_id) {
      setWorkbookView(null);
      return;
    }
    loadWorkbookView(excelData.excel_id);
  }, [excelData?.excel_id, refreshTrigger]);

  useEffect(() => {
    if (editingCell && editInputRef.current) {
      editInputRef.current.focus();
      editInputRef.current.select();
    }
  }, [editingCell]);

  useEffect(() => {
    if (onExpandedChange) onExpandedChange(expanded);
  }, [expanded, onExpandedChange]);

  useEffect(() => {
    if (!expanded) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !editingCell) {
        setExpanded(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [expanded, editingCell]);

  const sheets = workbookView?.sheets || [];
  const activeSheet =
    sheets.find((s) => s.name === activeSheetName) || sheets[0] || null;
  const isPrimarySheet = activeSheet?.name === excelData?.primary_sheet;

  const allRows = activeSheet?.rows || [];
  const maxCol = activeSheet?.max_col || (excelData?.preview_headers?.length || 1);
  const colWidths = activeSheet?.col_widths || Array(maxCol).fill(110);

  const filteredRows = allRows.filter((r) => {
    if (updatedOnly && isCompleted && isPrimarySheet && r.row_number > 1) {
      if (!matchedRowSet.has(r.row_number)) return false;
    }
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      return (r.cells || []).some(
        (c) =>
          c &&
          (String(c.v ?? '').toLowerCase().includes(q) ||
            String(c.f ?? '').toLowerCase().includes(q)),
      );
    }
    return true;
  });

  const getCellObj = (rowNumber, colIndex) => {
    const row = allRows.find((r) => r.row_number === rowNumber);
    return row?.cells?.[colIndex] || null;
  };

  const activeCellObj = selectedCell
    ? getCellObj(selectedCell.rowNumber, selectedCell.colIndex)
    : getCellObj(1, 0);

  const activeCellRef = selectedCell
    ? `${colIndexToLetter(selectedCell.colIndex)}${selectedCell.rowNumber}`
    : 'A1';

  // Formula bar shows the formula (e.g. =SUM(...)) if present, otherwise the cell value
  const activeFormulaBarValue = activeCellObj
    ? activeCellObj.f ?? activeCellObj.v ?? ''
    : '';

  const commitEdit = async (rowNumber, colIndex, nextVal) => {
    setEditingCell(null);
    const cell = getCellObj(rowNumber, colIndex);
    const prevRaw = cell ? (cell.f ?? cell.v ?? '') : '';
    const trimmed = String(nextVal ?? '').trim();
    if (trimmed === String(prevRaw).trim() || !onCellUpdate) return;
    setSaving(true);
    try {
      await onCellUpdate(rowNumber, colIndex, trimmed, activeSheet?.name);
      await loadWorkbookView(excelData.excel_id);
    } finally {
      setSaving(false);
    }
  };

  const startEditing = (rowNumber, colIndex) => {
    const cell = getCellObj(rowNumber, colIndex);
    setSelectedCell({ rowNumber, colIndex });
    setEditingCell({ rowNumber, colIndex });
    setEditValue(String(cell ? (cell.f ?? cell.v ?? '') : ''));
  };

  const moveSelection = (dRow, dCol) => {
    if (!filteredRows.length || !maxCol) return;
    const rowNums = filteredRows.map((r) => r.row_number);
    const curRowIdx = selectedCell ? rowNums.indexOf(selectedCell.rowNumber) : 0;
    const curColIdx = selectedCell ? selectedCell.colIndex : 0;

    const nextRowIdx = Math.max(0, Math.min(rowNums.length - 1, curRowIdx + dRow));
    const nextColIdx = Math.max(0, Math.min(maxCol - 1, curColIdx + dCol));
    setSelectedCell({ rowNumber: rowNums[nextRowIdx], colIndex: nextColIdx });
  };

  const handleGridKeyDown = (e) => {
    if (editingCell || !selectedCell) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      moveSelection(1, 0);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      moveSelection(-1, 0);
    } else if (e.key === 'ArrowRight' || e.key === 'Tab') {
      e.preventDefault();
      moveSelection(0, 1);
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      moveSelection(0, -1);
    } else if (e.key === 'Enter' || e.key === 'F2') {
      e.preventDefault();
      startEditing(selectedCell.rowNumber, selectedCell.colIndex);
    }
  };

  const renderSpreadsheet = (isModal) => (
    <div
      className={`flex flex-col overflow-hidden rounded-md border border-[#bfbfbf] bg-white text-[#1f2937] shadow-sm select-none ${
        isModal ? 'h-full w-full' : ''
      }`}
    >
      {/* Excel Green Title Bar (in Full Sheet modal) */}
      {isModal && (
        <div className="flex items-center justify-between bg-[#217346] px-3 py-2 text-white">
          <div className="flex items-center gap-2 text-xs font-semibold">
            <FileSpreadsheet className="h-4 w-4" />
            <span>
              {excelData.filename} — {activeSheet?.name || excelData.primary_sheet}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setExpanded(false)}
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-white/90 hover:bg-white/15"
            title="Exit Full Excel View (Esc)"
          >
            <Minimize2 className="h-3.5 w-3.5" />
            <span>Close</span>
          </button>
        </div>
      )}

      {/* Excel Formula Bar & Toolbar */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#d4d4d4] bg-[#f3f3f3] px-2 py-1.5 text-xs">
        <div
          className="flex h-6 min-w-[54px] items-center justify-center rounded-sm border border-[#c8c8c8] bg-white px-2 font-mono text-[11px] font-semibold text-[#1f2937]"
          title="Selected Cell"
        >
          {activeCellRef}
        </div>

        <div className="px-1 font-serif text-xs italic font-semibold text-[#6b7280]">fx</div>

        <input
          type="text"
          value={editingCell ? editValue : String(activeFormulaBarValue)}
          readOnly={!selectedCell}
          onChange={(e) => {
            if (!selectedCell) return;
            if (!editingCell) setEditingCell({ ...selectedCell });
            setEditValue(e.target.value);
          }}
          onKeyDown={async (e) => {
            if (!selectedCell) return;
            if (e.key === 'Enter') {
              e.preventDefault();
              await commitEdit(selectedCell.rowNumber, selectedCell.colIndex, e.currentTarget.value);
            } else if (e.key === 'Escape') {
              setEditingCell(null);
            }
          }}
          onBlur={async (e) => {
            if (editingCell && selectedCell) {
              await commitEdit(selectedCell.rowNumber, selectedCell.colIndex, e.currentTarget.value);
            }
          }}
          placeholder="Select a cell to view value or formula..."
          className="h-6 min-w-[140px] flex-1 rounded-sm border border-[#c8c8c8] bg-white px-2 font-mono text-[11px] text-[#111827] outline-none focus:border-[#217346]"
        />

        <div className="relative flex items-center">
          <Search className="pointer-events-none absolute left-2 h-3 w-3 text-[#6b7280]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Find in sheet..."
            className="h-6 w-32 rounded-sm border border-[#c8c8c8] bg-white pl-6 pr-5 text-[11px] text-[#111827] outline-none focus:border-[#217346]"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="absolute right-1 text-[#6b7280] hover:text-[#111827]"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        {!isModal && (
          <button
            type="button"
            onClick={() => setExpanded(true)}
            title="Open Full Excel Sheet View"
            className="inline-flex h-6 items-center gap-1 rounded-sm border border-[#217346]/40 bg-[#217346] px-2 text-[11px] font-medium text-white hover:bg-[#1a5c38]"
          >
            <Maximize2 className="h-3 w-3" />
            <span>Full Sheet</span>
          </button>
        )}
      </div>

      {/* Scrollable Exact Excel Grid */}
      <div
        ref={gridContainerRef}
        tabIndex={0}
        onKeyDown={handleGridKeyDown}
        className={`relative overflow-auto bg-white outline-none ${
          isModal ? 'flex-1' : 'h-[calc(100vh-260px)] min-h-[400px]'
        }`}
      >
        {viewLoading && !activeSheet ? (
          <div className="flex h-48 items-center justify-center gap-2 text-xs text-[#4b5563]">
            <Loader2 className="h-4 w-4 animate-spin text-[#217346]" />
            <span>Loading exact Excel sheet formatting...</span>
          </div>
        ) : (
          <table className="border-collapse text-left text-[11px] leading-tight">
            <thead className="sticky top-0 z-20">
              <tr>
                <th className="sticky left-0 z-30 h-6 w-11 min-w-[44px] border-r border-b border-[#bfbfbf] bg-[#e6e6e6] text-center font-normal text-[#4b5563]">
                  <div className="mx-auto h-0 w-0 border-b-[6px] border-l-[6px] border-b-[#9ca3af] border-l-transparent" />
                </th>
                {Array.from({ length: maxCol }).map((_, cIdx) => {
                  const isColActive = selectedCell?.colIndex === cIdx;
                  const w = colWidths[cIdx] || 100;
                  return (
                    <th
                      key={cIdx}
                      style={{ minWidth: `${w}px`, width: `${w}px` }}
                      className={`h-6 border-r border-b border-[#bfbfbf] px-2 text-center font-semibold ${
                        isColActive
                          ? 'border-b-2 border-b-[#217346] bg-[#d3e6db] text-[#217346]'
                          : 'bg-[#f3f3f3] text-[#374151]'
                      }`}
                    >
                      {colIndexToLetter(cIdx)}
                    </th>
                  );
                })}
              </tr>
            </thead>

            <tbody>
              {filteredRows.map((r) => {
                const isMatched = isPrimarySheet && matchedRowSet.has(r.row_number);
                const isRowActive = selectedCell?.rowNumber === r.row_number;

                return (
                  <tr key={r.row_number} style={{ height: `${r.height || 24}px` }}>
                    {/* Sticky Row Number Gutter */}
                    <td
                      className={`sticky left-0 z-10 w-11 min-w-[44px] border-r border-b border-[#c8c8c8] text-center font-mono text-[10px] ${
                        isRowActive
                          ? 'border-r-2 border-r-[#217346] bg-[#d3e6db] font-bold text-[#217346]'
                          : 'bg-[#f3f3f3] text-[#4b5563]'
                      }`}
                    >
                      {r.row_number}
                    </td>

                    {(r.cells || []).map((cell, cIdx) => {
                      // null means covered by a merged cell
                      if (cell === null) return null;

                      const isSelected =
                        selectedCell?.rowNumber === r.row_number &&
                        selectedCell?.colIndex === cIdx;
                      const isEditing =
                        editingCell?.rowNumber === r.row_number &&
                        editingCell?.colIndex === cIdx;

                      const s = cell.s || {};
                      const displayText = cell.v ?? '';
                      const hasFormula = Boolean(cell.f);

                      // Preserve exact Excel styles, falling back to matched row highlight only if cell has no custom bg
                      const bgColor =
                        s.bg || (isMatched ? '#e2efda' : '#ffffff');
                      const fgColor = s.fg || '#111827';
                      const b = s.borders || {};

                      const cellStyle = {
                        backgroundColor: bgColor,
                        color: fgColor,
                        fontWeight: s.bold ? 700 : 400,
                        fontStyle: s.italic ? 'italic' : 'normal',
                        textDecoration: s.underline ? 'underline' : 'none',
                        fontSize: s.fontSize ? `${Math.max(10, Math.min(18, s.fontSize))}px` : undefined,
                        textAlign: s.align || (displayText === 'P' || displayText === 'Present' ? 'center' : 'left'),
                        verticalAlign: s.valign || 'middle',
                        whiteSpace: s.wrap ? 'pre-wrap' : 'nowrap',
                        borderTop: borderCss(b.top),
                        borderBottom: borderCss(b.bottom) || '1px solid #d4d4d4',
                        borderLeft: borderCss(b.left),
                        borderRight: borderCss(b.right) || '1px solid #d4d4d4',
                        maxWidth: `${Math.max(colWidths[cIdx] || 100, (cell.colSpan || 1) * 100)}px`,
                      };

                      return (
                        <td
                          key={cIdx}
                          rowSpan={cell.rowSpan || undefined}
                          colSpan={cell.colSpan || undefined}
                          style={cellStyle}
                          onClick={() => {
                            if (!isEditing) {
                              setSelectedCell({ rowNumber: r.row_number, colIndex: cIdx });
                            }
                          }}
                          onDoubleClick={() => startEditing(r.row_number, cIdx)}
                          title={hasFormula ? `${cell.f} → ${displayText}` : String(displayText)}
                          className={`relative px-2 py-0.5 ${
                            isEditing ? 'p-0' : 'overflow-hidden text-ellipsis'
                          } ${
                            isSelected && !isEditing
                              ? 'z-10 outline outline-2 -outline-offset-2 outline-[#217346]'
                              : ''
                          }`}
                        >
                          {isEditing ? (
                            <input
                              ref={editInputRef}
                              type="text"
                              value={editValue}
                              onChange={(e) => setEditValue(e.target.value)}
                              onBlur={() => commitEdit(r.row_number, cIdx, editValue)}
                              onKeyDown={async (e) => {
                                if (e.key === 'Enter') {
                                  e.preventDefault();
                                  await commitEdit(r.row_number, cIdx, editValue);
                                  moveSelection(1, 0);
                                } else if (e.key === 'Tab') {
                                  e.preventDefault();
                                  await commitEdit(r.row_number, cIdx, editValue);
                                  moveSelection(0, 1);
                                } else if (e.key === 'Escape') {
                                  e.preventDefault();
                                  setEditingCell(null);
                                }
                              }}
                              className="h-full w-full border-2 border-[#217346] bg-white px-1.5 text-[11px] font-normal text-[#111827] outline-none"
                            />
                          ) : (
                            displayText
                          )}

                          {/* Subtle top-right green triangle on formula cells (like Excel) */}
                          {hasFormula && !isEditing && (
                            <span
                              className="pointer-events-none absolute top-0 right-0 h-0 w-0 border-t-[5px] border-l-[5px] border-t-[#217346] border-l-transparent"
                              title={`Formula: ${cell.f}`}
                            />
                          )}

                          {/* Active cell fill-handle */}
                          {isSelected && !isEditing && (
                            <span className="pointer-events-none absolute right-0 bottom-0 h-1.5 w-1.5 bg-[#217346]" />
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Excel Bottom Sheet Tabs & Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#bfbfbf] bg-[#e6e6e6] px-2 py-1 text-[11px]">
        <div className="flex items-center gap-1 overflow-x-auto">
          {(sheets.length ? sheets.map((s) => s.name) : [excelData.primary_sheet || 'Sheet1']).map(
            (name) => {
              const isActive = name === (activeSheet?.name || excelData.primary_sheet);
              return (
                <button
                  key={name}
                  type="button"
                  onClick={() => {
                    setActiveSheetName(name);
                    setSelectedCell(null);
                    setEditingCell(null);
                  }}
                  className={`rounded-t-sm px-2.5 py-0.5 font-medium transition ${
                    isActive
                      ? 'border-b-2 border-[#217346] bg-white font-semibold text-[#217346] shadow-xs'
                      : 'text-[#4b5563] hover:bg-[#d9d9d9]'
                  }`}
                >
                  {name}
                </button>
              );
            },
          )}
        </div>
        <div className="flex items-center gap-3 text-[10px] text-[#4b5563]">
          {saving && <span className="font-semibold text-[#217346]">Saving...</span>}
          {viewLoading && activeSheet && (
            <span className="text-[#217346]">Refreshing...</span>
          )}
          <span>
            {filteredRows.length} rows × {maxCol} cols
          </span>
          <span className="font-medium text-[#217346]">Ready</span>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {renderSpreadsheet(false)}

      {expanded && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-3 backdrop-blur-xs"
          onClick={(e) => {
            if (e.target === e.currentTarget) setExpanded(false);
          }}
        >
          <div className="h-[92vh] w-[96vw] overflow-hidden rounded-lg shadow-2xl">
            {renderSpreadsheet(true)}
          </div>
        </div>
      )}
    </>
  );
}
