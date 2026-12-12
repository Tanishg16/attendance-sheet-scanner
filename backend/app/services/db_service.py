import json
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.excel_reader import ExcelWorkbookData
from app.services.job_store import STORAGE_DIR

DB_PATH = STORAGE_DIR / "attendance.db"
WORKBOOKS_DIR = STORAGE_DIR / "workbooks"
WORKBOOKS_DIR.mkdir(parents=True, exist_ok=True)


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = _get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS master_workbooks (
                excel_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                primary_sheet TEXT NOT NULL,
                summary_sheet TEXT,
                header_row INTEGER NOT NULL,
                column_mapping_json TEXT NOT NULL,
                date_columns_json TEXT NOT NULL,
                raw_headers_json TEXT NOT NULL,
                centers_json TEXT NOT NULL,
                employee_count INTEGER NOT NULL,
                total_row_index INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS master_employees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                excel_id TEXT NOT NULL,
                row_number INTEGER NOT NULL,
                state TEXT,
                city TEXT,
                center_name TEXT,
                representative TEXT,
                employee_name TEXT,
                contact_number TEXT,
                aadhaar_number TEXT,
                raw_cells_json TEXT NOT NULL,
                FOREIGN KEY (excel_id) REFERENCES master_workbooks(excel_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_master_employees_excel
            ON master_employees(excel_id);

            CREATE TABLE IF NOT EXISTS master_attendance_updates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                excel_id TEXT NOT NULL,
                row_number INTEGER NOT NULL,
                date_header TEXT NOT NULL,
                mark_value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(excel_id, row_number, date_header)
            );

            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                level TEXT NOT NULL DEFAULT 'info',
                source TEXT NOT NULL DEFAULT 'system',
                job_id TEXT DEFAULT '',
                message TEXT NOT NULL,
                details TEXT DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_activity_logs_created
            ON activity_logs(created_at);
            """
        )
        conn.commit()
    finally:
        conn.close()


def log_activity(
    level: str,
    source: str,
    message: str,
    job_id: str = "",
    details: str = "",
) -> None:
    """Persist a lightweight activity log entry and prune logs older than 12 hours."""
    try:
        now = time.time()
        cutoff = now - 12 * 3600
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO activity_logs (created_at, level, source, job_id, message, details) VALUES (?, ?, ?, ?, ?, ?)",
                (now, level.lower(), source, job_id or "", message, details or ""),
            )
            conn.execute("DELETE FROM activity_logs WHERE created_at < ?", (cutoff,))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        # Logging must never interrupt main workflow
        pass


def get_recent_logs(hours: float = 8.0, level: str = "", limit: int = 300) -> List[Dict[str, Any]]:
    """Return activity logs from the last `hours` hours (newest first)."""
    cutoff = time.time() - max(0.5, min(hours, 24.0)) * 3600
    conn = _get_conn()
    try:
        if level and level.lower() in ("info", "success", "warning", "error"):
            rows = conn.execute(
                """
                SELECT id, created_at, level, source, job_id, message, details
                FROM activity_logs
                WHERE created_at >= ? AND level = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (cutoff, level.lower(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, level, source, job_id, message, details
                FROM activity_logs
                WHERE created_at >= ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "timestamp": datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M:%S"),
            "level": r["level"],
            "source": r["source"],
            "job_id": r["job_id"] or "",
            "message": r["message"],
            "details": r["details"] or "",
        }
        for r in rows
    ]


def delete_workbook_from_db(excel_id: str) -> bool:
    """Remove a saved Master Excel and its stored files from SQLite and disk."""
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM master_attendance_updates WHERE excel_id = ?", (excel_id,))
        conn.execute("DELETE FROM master_employees WHERE excel_id = ?", (excel_id,))
        cur = conn.execute("DELETE FROM master_workbooks WHERE excel_id = ?", (excel_id,))
        conn.commit()
        deleted = cur.rowcount > 0
    finally:
        conn.close()

    wb_dir = WORKBOOKS_DIR / excel_id
    if wb_dir.exists():
        shutil.rmtree(wb_dir, ignore_errors=True)
    return deleted


init_db()


def save_workbook_to_db(excel_id: str, filename: str, stored_path: Path, data: ExcelWorkbookData) -> None:
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO master_workbooks (
                excel_id, filename, stored_path, primary_sheet, summary_sheet,
                header_row, column_mapping_json, date_columns_json, raw_headers_json,
                centers_json, employee_count, total_row_index
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                excel_id,
                filename,
                str(stored_path),
                data.primary_sheet,
                data.summary_sheet,
                data.header_row,
                json.dumps(data.column_mapping),
                json.dumps(data.date_columns),
                json.dumps(data.raw_headers),
                json.dumps(data.centers),
                len(data.employees),
                data.total_row_index,
            ),
        )
        conn.execute("DELETE FROM master_employees WHERE excel_id = ?", (excel_id,))
        conn.executemany(
            """
            INSERT INTO master_employees (
                excel_id, row_number, state, city, center_name, representative,
                employee_name, contact_number, aadhaar_number, raw_cells_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    excel_id,
                    emp["row_number"],
                    emp["state"],
                    emp["city"],
                    emp["center_name"],
                    emp["representative"],
                    emp["employee_name"],
                    emp["contact_number"],
                    emp["aadhaar_number"],
                    json.dumps(emp.get("raw_cells", [])),
                )
                for emp in data.employees
            ],
        )
        conn.commit()
    finally:
        conn.close()


def delete_workbook_from_db(excel_id: str) -> bool:
    """Remove a saved Master Excel and its stored files from SQLite and disk."""
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM master_attendance_updates WHERE excel_id = ?", (excel_id,))
        conn.execute("DELETE FROM master_employees WHERE excel_id = ?", (excel_id,))
        cur = conn.execute("DELETE FROM master_workbooks WHERE excel_id = ?", (excel_id,))
        conn.commit()
        deleted = cur.rowcount > 0
    finally:
        conn.close()

    wb_dir = WORKBOOKS_DIR / excel_id
    if wb_dir.exists():
        shutil.rmtree(wb_dir, ignore_errors=True)
    return deleted


def list_workbooks_from_db() -> List[Dict[str, Any]]:
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT excel_id, filename, primary_sheet, employee_count,
                   date_columns_json, centers_json, created_at
            FROM master_workbooks
            ORDER BY created_at DESC
            """
        ).fetchall()
        out = []
        for r in rows:
            date_cols = json.loads(r["date_columns_json"])
            centers = json.loads(r["centers_json"])
            out.append(
                {
                    "excel_id": r["excel_id"],
                    "filename": r["filename"],
                    "primary_sheet": r["primary_sheet"],
                    "employee_count": r["employee_count"],
                    "date_count": len(date_cols),
                    "center_count": len(centers),
                    "created_at": r["created_at"],
                }
            )
        return out
    finally:
        conn.close()


def get_workbook_meta_from_db(excel_id: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM master_workbooks WHERE excel_id = ?", (excel_id,)
        ).fetchone()
        if not row:
            return None
        return dict(row)
    finally:
        conn.close()


def record_attendance_updates_in_db(
    excel_id: str, updates: List[Dict[str, Any]], updated_path: Optional[Path] = None, updated_data: Optional[ExcelWorkbookData] = None
) -> None:
    conn = _get_conn()
    try:
        if updates:
            conn.executemany(
                """
                INSERT INTO master_attendance_updates (excel_id, row_number, date_header, mark_value)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(excel_id, row_number, date_header)
                DO UPDATE SET mark_value = excluded.mark_value, updated_at = CURRENT_TIMESTAMP
                """,
                [(excel_id, u["row_number"], u["date_header"], u["mark_value"]) for u in updates],
            )
        if updated_path and updated_data:
            conn.execute(
                """
                UPDATE master_workbooks
                SET stored_path = ?, date_columns_json = ?, raw_headers_json = ?, employee_count = ?
                WHERE excel_id = ?
                """,
                (
                    str(updated_path),
                    json.dumps(updated_data.date_columns),
                    json.dumps(updated_data.raw_headers),
                    len(updated_data.employees),
                    excel_id,
                ),
            )
            conn.execute("DELETE FROM master_employees WHERE excel_id = ?", (excel_id,))
            conn.executemany(
                """
                INSERT INTO master_employees (
                    excel_id, row_number, state, city, center_name, representative,
                    employee_name, contact_number, aadhaar_number, raw_cells_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        excel_id,
                        emp["row_number"],
                        emp["state"],
                        emp["city"],
                        emp["center_name"],
                        emp["representative"],
                        emp["employee_name"],
                        emp["contact_number"],
                        emp["aadhaar_number"],
                        json.dumps(emp.get("raw_cells", [])),
                    )
                    for emp in updated_data.employees
                ],
            )
        conn.commit()
    finally:
        conn.close()


def delete_workbook_from_db(excel_id: str) -> bool:
    """Remove a saved Master Excel and its stored files from SQLite and disk."""
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM master_attendance_updates WHERE excel_id = ?", (excel_id,))
        conn.execute("DELETE FROM master_employees WHERE excel_id = ?", (excel_id,))
        cur = conn.execute("DELETE FROM master_workbooks WHERE excel_id = ?", (excel_id,))
        conn.commit()
        deleted = cur.rowcount > 0
    finally:
        conn.close()

    wb_dir = WORKBOOKS_DIR / excel_id
    if wb_dir.exists():
        shutil.rmtree(wb_dir, ignore_errors=True)
    return deleted
