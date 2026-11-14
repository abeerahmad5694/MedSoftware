"""
Data Backup Module — MySQL & SQLite Database Backup Engine
─────────────────────────────────────────────────────────────────
Features:
  • 100% Python Standard Library (zipfile, sqlite3, subprocess, os, time, shutil)
    Zero external packages required.
  • One reusable function `perform_database_backup(...)` that can be called
    anywhere: Web UI, Cron, CLI, Celery, or Django Management Command.
  • Lightning-fast & reliable:
      - SQLite: Uses native Python sqlite3 online backup API (atomic, non-locking).
      - MySQL: Streams mysqldump.exe directly and compresses with ZIP_DEFLATED.
  • Full user control: Customizable backup directory and mysqldump binary path.
  • Comprehensive error handling with detailed logging and user-friendly messages.
"""

import os
import sys
import time
import json
import shutil
import zipfile
import sqlite3
import subprocess
import logging
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.shortcuts import render
from django.http import JsonResponse, HttpResponse, Http404
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════
#  DEFAULT PATHS (Configurable by user)
# ═══════════════════════════════════════════════════════════════

DEFAULT_MYSQLDUMP_DIR = r"D:\AlphaPOS\server\bin\mysql\mysql-8.4.3-winx64\bin"
DEFAULT_SQLITE_DIR = r"D:\AlphaPOS\AlphaPOS\sqlite3"
DEFAULT_BACKUP_DIR = r"D:\AlphaPOS-Backup"

# Fallback directory if D:\ does not exist
FALLBACK_BACKUP_DIR = r"C:\AlphaPOS-Backup"

CONFIG_FILE_PATH = os.path.join(settings.BASE_DIR, "backup_config.json")


def get_backup_config() -> dict:
    """Load user-defined backup paths from backup_config.json or defaults."""
    default_dir = DEFAULT_BACKUP_DIR if os.path.exists("D:\\") else FALLBACK_BACKUP_DIR
    cfg = {
        "backup_dir": default_dir,
        "mysqldump_bin_dir": DEFAULT_MYSQLDUMP_DIR,
        "sqlite_bin_dir": DEFAULT_SQLITE_DIR,
    }
    if os.path.isfile(CONFIG_FILE_PATH):
        try:
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict):
                    cfg.update({k: v for k, v in saved.items() if v})
        except Exception as exc:
            logger.warning("Could not read backup_config.json: %s", exc)
    return cfg


def save_backup_config(cfg: dict) -> None:
    """Save user-defined backup paths to backup_config.json."""
    try:
        with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as exc:
        logger.error("Could not write backup_config.json: %s", exc)
        raise


def format_file_size(size_bytes: int) -> str:
    """Format bytes into human-readable string (KB, MB, GB)."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.2f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


# ═══════════════════════════════════════════════════════════════
#  CORE BACKUP ENGINE — One function callable anywhere
# ═══════════════════════════════════════════════════════════════

def perform_database_backup(
    destination_dir: str = None,
    mysqldump_bin_dir: str = None,
    sqlite_bin_dir: str = None,
    db_alias: str = "default",
) -> dict:
    """
    Executes a complete, compressed ZIP backup of the specified database.
    Works seamlessly for both SQLite and MySQL.

    Args:
        destination_dir: Target directory where the .zip file will be saved.
        mysqldump_bin_dir: Directory containing mysqldump.exe (for MySQL).
        sqlite_bin_dir: Custom directory for sqlite (optional).
        db_alias: Django DB alias in settings.DATABASES (default: 'default').

    Returns:
        dict with keys:
            success (bool)
            db_engine (str)
            backup_file (str): Full path to generated .zip
            file_name (str): Basename of .zip
            file_size_bytes (int)
            file_size_display (str)
            duration_seconds (float)
            timestamp (str)
            message (str)
            error (str or None)
    """
    start_time = time.time()
    cfg = get_backup_config()

    target_dir = destination_dir or cfg.get("backup_dir") or DEFAULT_BACKUP_DIR
    mysql_bin = mysqldump_bin_dir or cfg.get("mysqldump_bin_dir") or DEFAULT_MYSQLDUMP_DIR

    # Ensure destination directory exists
    try:
        os.makedirs(target_dir, exist_ok=True)
    except Exception as exc:
        # Fallback to local BASE_DIR/backups if primary fails
        local_fallback = os.path.join(settings.BASE_DIR, "backups")
        logger.warning("Failed to create target dir %r (%s), falling back to %r", target_dir, exc, local_fallback)
        target_dir = local_fallback
        os.makedirs(target_dir, exist_ok=True)

    db_settings = settings.DATABASES.get(db_alias, {})
    engine = db_settings.get("ENGINE", "").lower()
    timestamp_str = datetime.now().strftime("%Y-%m-%d_%H%M%S")

    # ─────────────────────────────────────────────────────────────
    #  A. SQLite Backup (Atomic, Online, Non-locking)
    # ─────────────────────────────────────────────────────────────
    if "sqlite" in engine:
        source_db_path = db_settings.get("NAME")
        if not source_db_path or not os.path.exists(source_db_path):
            return {
                "success": False,
                "db_engine": "sqlite3",
                "backup_file": None,
                "file_name": None,
                "file_size_bytes": 0,
                "file_size_display": "0 B",
                "duration_seconds": round(time.time() - start_time, 2),
                "timestamp": timestamp_str,
                "message": f"SQLite database file not found at: {source_db_path}",
                "error": "DatabaseFileNotFound",
            }

        zip_filename = f"alphapos_backup_sqlite_{timestamp_str}.zip"
        zip_filepath = os.path.join(target_dir, zip_filename)
        temp_db_copy = os.path.join(target_dir, f"_temp_{timestamp_str}.sqlite3")

        try:
            # 1. Atomic online backup using Python sqlite3 API
            src_conn = sqlite3.connect(source_db_path)
            dest_conn = sqlite3.connect(temp_db_copy)
            with dest_conn:
                src_conn.backup(dest_conn)
            dest_conn.close()
            src_conn.close()

            # 2. Compress into final ZIP
            with zipfile.ZipFile(zip_filepath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
                # Include the clean database file
                zipf.write(temp_db_copy, arcname="db.sqlite3")
                # Also include an info manifest
                manifest = {
                    "system": "AlphaPOS Enterprise",
                    "backup_type": "SQLite",
                    "source_path": str(source_db_path),
                    "created_at": datetime.now().isoformat(),
                    "django_db_alias": db_alias,
                }
                zipf.writestr("backup_info.json", json.dumps(manifest, indent=2))

            # 3. Clean up temp db
            if os.path.exists(temp_db_copy):
                os.remove(temp_db_copy)

            file_size = os.path.getsize(zip_filepath)
            duration = round(time.time() - start_time, 2)

            return {
                "success": True,
                "db_engine": "sqlite3",
                "backup_file": zip_filepath,
                "file_name": zip_filename,
                "file_size_bytes": file_size,
                "file_size_display": format_file_size(file_size),
                "duration_seconds": duration,
                "timestamp": timestamp_str,
                "message": f"SQLite database successfully backed up to {zip_filename} in {duration}s",
                "error": None,
            }

        except Exception as exc:
            logger.exception("SQLite backup failed")
            if os.path.exists(temp_db_copy):
                try:
                    os.remove(temp_db_copy)
                except Exception:
                    pass
            return {
                "success": False,
                "db_engine": "sqlite3",
                "backup_file": None,
                "file_name": None,
                "file_size_bytes": 0,
                "file_size_display": "0 B",
                "duration_seconds": round(time.time() - start_time, 2),
                "timestamp": timestamp_str,
                "message": f"SQLite backup failed: {str(exc)}",
                "error": str(exc),
            }

    # ─────────────────────────────────────────────────────────────
    #  B. MySQL Backup (mysqldump.exe + ZIP)
    # ─────────────────────────────────────────────────────────────
    elif "mysql" in engine:
        db_name = db_settings.get("NAME")
        user = db_settings.get("USER", "root") or "root"
        password = db_settings.get("PASSWORD", "")
        host = db_settings.get("HOST", "127.0.0.1") or "127.0.0.1"
        port = str(db_settings.get("PORT", 3306) or 3306)

        # Resolve mysqldump executable path
        mysqldump_exe = None
        candidates = [
            os.path.join(mysql_bin, "mysqldump.exe"),
            os.path.join(mysql_bin, "mysqldump"),
            mysql_bin if mysql_bin.lower().endswith("mysqldump.exe") else None,
            os.path.join(DEFAULT_MYSQLDUMP_DIR, "mysqldump.exe"),
            shutil.which("mysqldump"),
            r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqldump.exe",
            r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe",
            r"C:\xampp\mysql\bin\mysqldump.exe",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                mysqldump_exe = cand
                break

        if not mysqldump_exe:
            return {
                "success": False,
                "db_engine": "mysql",
                "backup_file": None,
                "file_name": None,
                "file_size_bytes": 0,
                "file_size_display": "0 B",
                "duration_seconds": round(time.time() - start_time, 2),
                "timestamp": timestamp_str,
                "message": f"mysqldump.exe not found at '{mysql_bin}'. Please check and configure the correct MySQL bin path.",
                "error": "MysqldumpNotFound",
            }

        zip_filename = f"alphapos_backup_mysql_{timestamp_str}.zip"
        zip_filepath = os.path.join(target_dir, zip_filename)
        temp_sql_file = os.path.join(target_dir, f"_dump_{timestamp_str}.sql")

        cmd = [
            mysqldump_exe,
            f"--host={host}",
            f"--port={port}",
            f"--user={user}",
            "--single-transaction",
            "--quick",
            "--routines",
            "--triggers",
            "--events",
            "--hex-blob",
            "--default-character-set=utf8mb4",
            db_name,
        ]

        env = os.environ.copy()
        if password:
            env["MYSQL_PWD"] = password

        try:
            # 1. Stream mysqldump to temporary SQL file
            with open(temp_sql_file, "wb") as f_out:
                proc = subprocess.run(
                    cmd,
                    stdout=f_out,
                    stderr=subprocess.PIPE,
                    env=env,
                    timeout=900,  # 15 minutes safety timeout
                )

            if proc.returncode != 0:
                err_msg = proc.stderr.decode(errors="replace").strip()
                raise RuntimeError(f"mysqldump failed (code {proc.returncode}): {err_msg}")

            # 2. Compress into ZIP archive
            with zipfile.ZipFile(zip_filepath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
                zipf.write(temp_sql_file, arcname=f"{db_name}.sql")
                manifest = {
                    "system": "AlphaPOS Enterprise",
                    "backup_type": "MySQL",
                    "database": db_name,
                    "host": host,
                    "port": port,
                    "created_at": datetime.now().isoformat(),
                    "mysqldump_binary": mysqldump_exe,
                }
                zipf.writestr("backup_info.json", json.dumps(manifest, indent=2))

            # 3. Clean up temp SQL
            if os.path.exists(temp_sql_file):
                os.remove(temp_sql_file)

            file_size = os.path.getsize(zip_filepath)
            duration = round(time.time() - start_time, 2)

            return {
                "success": True,
                "db_engine": "mysql",
                "backup_file": zip_filepath,
                "file_name": zip_filename,
                "file_size_bytes": file_size,
                "file_size_display": format_file_size(file_size),
                "duration_seconds": duration,
                "timestamp": timestamp_str,
                "message": f"MySQL database successfully backed up to {zip_filename} in {duration}s",
                "error": None,
            }

        except Exception as exc:
            logger.exception("MySQL backup failed")
            if os.path.exists(temp_sql_file):
                try:
                    os.remove(temp_sql_file)
                except Exception:
                    pass
            return {
                "success": False,
                "db_engine": "mysql",
                "backup_file": None,
                "file_name": None,
                "file_size_bytes": 0,
                "file_size_display": "0 B",
                "duration_seconds": round(time.time() - start_time, 2),
                "timestamp": timestamp_str,
                "message": f"MySQL backup failed: {str(exc)}",
                "error": str(exc),
            }

    else:
        return {
            "success": False,
            "db_engine": engine,
            "backup_file": None,
            "file_name": None,
            "file_size_bytes": 0,
            "file_size_display": "0 B",
            "duration_seconds": 0,
            "timestamp": timestamp_str,
            "message": f"Unsupported database engine for automatic backup: {engine}",
            "error": "UnsupportedEngine",
        }


# ═══════════════════════════════════════════════════════════════
#  CORE RESTORE ENGINE — One function callable anywhere
# ═══════════════════════════════════════════════════════════════

def perform_database_restore(
    zip_filepath_or_name: str,
    mysql_bin_dir: str = None,
    backup_dir: str = None,
    db_alias: str = "default",
) -> dict:
    """
    Restores the database from a compressed .zip backup file.
    Works seamlessly for both SQLite and MySQL.

    Args:
        zip_filepath_or_name: Basename or full path of the .zip backup archive.
        mysql_bin_dir: Directory containing mysql.exe (for MySQL).
        backup_dir: Folder where backup zip files are located.
        db_alias: Django DB alias in settings.DATABASES (default: 'default').

    Returns:
        dict: {
            "success": bool,
            "db_engine": str,
            "message": str,
            "duration_seconds": float,
            "restored_from": str,
            "error": str or None
        }
    """
    start_time = time.time()
    cfg = get_backup_config()
    target_dir = backup_dir or cfg.get("backup_dir") or DEFAULT_BACKUP_DIR
    mysql_bin = mysql_bin_dir or cfg.get("mysqldump_bin_dir") or DEFAULT_MYSQLDUMP_DIR

    # Resolve zip file path
    safe_name = os.path.basename(zip_filepath_or_name)
    if os.path.isabs(zip_filepath_or_name) and os.path.isfile(zip_filepath_or_name):
        zip_path = zip_filepath_or_name
    else:
        zip_path = os.path.join(target_dir, safe_name)
        if not os.path.isfile(zip_path):
            local_fallback = os.path.join(settings.BASE_DIR, "backups", safe_name)
            if os.path.isfile(local_fallback):
                zip_path = local_fallback
            else:
                return {
                    "success": False,
                    "db_engine": "unknown",
                    "message": f"Backup archive '{safe_name}' not found in '{target_dir}'.",
                    "duration_seconds": 0,
                    "restored_from": safe_name,
                    "error": "FileNotFound",
                }

    if not zipfile.is_zipfile(zip_path):
        return {
            "success": False,
            "db_engine": "unknown",
            "message": f"File '{safe_name}' is not a valid ZIP archive.",
            "duration_seconds": 0,
            "restored_from": safe_name,
            "error": "InvalidZipFile",
        }

    db_settings = settings.DATABASES.get(db_alias, {})
    engine = db_settings.get("ENGINE", "").lower()
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")

    # ─────────────────────────────────────────────────────────────
    #  A. SQLite Restore
    # ─────────────────────────────────────────────────────────────
    if "sqlite" in engine:
        source_db_path = db_settings.get("NAME")
        if not source_db_path:
            return {
                "success": False,
                "db_engine": "sqlite3",
                "message": "SQLite database path not configured in settings.",
                "duration_seconds": 0,
                "restored_from": safe_name,
                "error": "ConfigurationError",
            }

        temp_extracted = os.path.join(target_dir, f"_restore_temp_{timestamp_str}.db")

        try:
            with zipfile.ZipFile(zip_path, "r") as zipf:
                namelist = zipf.namelist()
                # Find database file
                db_entry = None
                for name in namelist:
                    if name.lower().endswith((".sqlite3", ".db")) and not name.startswith("__MACOSX"):
                        db_entry = name
                        break

                sql_entry = None
                if not db_entry:
                    for name in namelist:
                        if name.lower().endswith(".sql") and not name.startswith("__MACOSX"):
                            sql_entry = name
                            break

                if not db_entry and not sql_entry:
                    return {
                        "success": False,
                        "db_engine": "sqlite3",
                        "message": f"No valid database (.sqlite3 / .db / .sql) found in '{safe_name}'.",
                        "duration_seconds": round(time.time() - start_time, 2),
                        "restored_from": safe_name,
                        "error": "NoDatabaseInArchive",
                    }

                if db_entry:
                    with zipf.open(db_entry) as zf, open(temp_extracted, "wb") as out_f:
                        shutil.copyfileobj(zf, out_f)

                    # Integrity check on extracted database
                    test_conn = sqlite3.connect(temp_extracted)
                    cur = test_conn.cursor()
                    cur.execute("PRAGMA integrity_check;")
                    row = cur.fetchone()
                    test_conn.close()
                    if not row or row[0].lower() != "ok":
                        raise ValueError(f"SQLite integrity check failed on archive contents: {row}")

                elif sql_entry:
                    test_conn = sqlite3.connect(temp_extracted)
                    sql_text = zipf.read(sql_entry).decode("utf-8", errors="replace")
                    test_conn.executescript(sql_text)
                    test_conn.close()

            # Close all active Django DB connections to release file locks on Windows
            from django.db import connections
            for conn in connections.all():
                try:
                    conn.close()
                except Exception:
                    pass

            # Make a pre-restore safety copy of current active database
            if os.path.isfile(source_db_path):
                bak_path = f"{source_db_path}.pre_restore_{timestamp_str}.bak"
                try:
                    shutil.copy2(source_db_path, bak_path)
                except Exception as exc:
                    logger.warning("Could not create pre-restore safety copy: %s", exc)

            # Atomic copy to active database file
            shutil.copy2(temp_extracted, source_db_path)

            if os.path.exists(temp_extracted):
                os.remove(temp_extracted)

            duration = round(time.time() - start_time, 2)
            return {
                "success": True,
                "db_engine": "sqlite3",
                "message": f"SQLite database successfully restored from '{safe_name}' in {duration}s.",
                "duration_seconds": duration,
                "restored_from": safe_name,
                "error": None,
            }

        except Exception as exc:
            logger.exception("SQLite restore failed")
            if os.path.exists(temp_extracted):
                try:
                    os.remove(temp_extracted)
                except Exception:
                    pass
            return {
                "success": False,
                "db_engine": "sqlite3",
                "message": f"SQLite restore failed: {str(exc)}",
                "duration_seconds": round(time.time() - start_time, 2),
                "restored_from": safe_name,
                "error": str(exc),
            }

    # ─────────────────────────────────────────────────────────────
    #  B. MySQL Restore (mysql.exe import)
    # ─────────────────────────────────────────────────────────────
    elif "mysql" in engine:
        db_name = db_settings.get("NAME")
        user = db_settings.get("USER", "root") or "root"
        password = db_settings.get("PASSWORD", "")
        host = db_settings.get("HOST", "127.0.0.1") or "127.0.0.1"
        port = str(db_settings.get("PORT", 3306) or 3306)

        # Locate mysql.exe
        mysql_exe = None
        candidates = [
            os.path.join(mysql_bin, "mysql.exe"),
            os.path.join(mysql_bin, "mysql"),
            os.path.join(DEFAULT_MYSQLDUMP_DIR, "mysql.exe"),
            shutil.which("mysql"),
            r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe",
            r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe",
            r"C:\xampp\mysql\bin\mysql.exe",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                mysql_exe = cand
                break

        if not mysql_exe:
            return {
                "success": False,
                "db_engine": "mysql",
                "message": f"mysql.exe client binary not found at '{mysql_bin}'. Please configure the correct MySQL bin directory.",
                "duration_seconds": round(time.time() - start_time, 2),
                "restored_from": safe_name,
                "error": "MysqlClientNotFound",
            }

        temp_sql_file = os.path.join(target_dir, f"_restore_dump_{timestamp_str}.sql")

        try:
            with zipfile.ZipFile(zip_path, "r") as zipf:
                sql_entry = None
                for name in zipf.namelist():
                    if name.lower().endswith(".sql") and not name.startswith("__MACOSX"):
                        sql_entry = name
                        break

                if not sql_entry:
                    return {
                        "success": False,
                        "db_engine": "mysql",
                        "message": f"No .sql dump found in backup archive '{safe_name}'.",
                        "duration_seconds": round(time.time() - start_time, 2),
                        "restored_from": safe_name,
                        "error": "NoSqlInArchive",
                    }

                with zipf.open(sql_entry) as zf, open(temp_sql_file, "wb") as out_f:
                    shutil.copyfileobj(zf, out_f)

            cmd = [
                mysql_exe,
                f"--host={host}",
                f"--port={port}",
                f"--user={user}",
                "--default-character-set=utf8mb4",
                db_name,
            ]

            env = os.environ.copy()
            if password:
                env["MYSQL_PWD"] = password

            with open(temp_sql_file, "rb") as f_in:
                proc = subprocess.run(
                    cmd,
                    stdin=f_in,
                    stderr=subprocess.PIPE,
                    env=env,
                    timeout=1200,  # 20 minutes timeout for large databases
                )

            if proc.returncode != 0:
                err_msg = proc.stderr.decode(errors="replace").strip()
                raise RuntimeError(f"mysql import failed (code {proc.returncode}): {err_msg}")

            duration = round(time.time() - start_time, 2)
            return {
                "success": True,
                "db_engine": "mysql",
                "message": f"MySQL database successfully restored from '{safe_name}' in {duration}s.",
                "duration_seconds": duration,
                "restored_from": safe_name,
                "error": None,
            }

        except Exception as exc:
            logger.exception("MySQL restore failed")
            return {
                "success": False,
                "db_engine": "mysql",
                "message": f"MySQL restore failed: {str(exc)}",
                "duration_seconds": round(time.time() - start_time, 2),
                "restored_from": safe_name,
                "error": str(exc),
            }
        finally:
            if os.path.exists(temp_sql_file):
                try:
                    os.remove(temp_sql_file)
                except Exception:
                    pass

    else:
        return {
            "success": False,
            "db_engine": engine,
            "message": f"Unsupported database engine for automatic restore: {engine}",
            "duration_seconds": 0,
            "restored_from": safe_name,
            "error": "UnsupportedEngine",
        }


# ═══════════════════════════════════════════════════════════════
#  HELPER: List Existing Backups
# ═══════════════════════════════════════════════════════════════

def get_existing_backups(backup_dir: str = None) -> list:
    """Return sorted list of existing .zip backups with file details."""
    target_dir = backup_dir or get_backup_config().get("backup_dir") or DEFAULT_BACKUP_DIR
    if not os.path.isdir(target_dir):
        return []

    backups = []
    try:
        for entry in os.scandir(target_dir):
            if entry.is_file() and entry.name.lower().endswith(".zip") and not entry.name.startswith("_temp"):
                stat = entry.stat()
                backups.append({
                    "file_name": entry.name,
                    "file_path": entry.path,
                    "file_size_bytes": stat.st_size,
                    "file_size_display": format_file_size(stat.st_size),
                    "modified_time": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "mtime_raw": stat.st_mtime,
                })
        # Sort newest first
        backups.sort(key=lambda x: x["mtime_raw"], reverse=True)
    except Exception as exc:
        logger.error("Error listing backups in %r: %s", target_dir, exc)

    return backups


# ═══════════════════════════════════════════════════════════════
#  VIEWS
# ═══════════════════════════════════════════════════════════════

@login_required
def data_backup_page(request):
    """Render the Data Backup Studio page."""
    cfg = get_backup_config()
    db_settings = settings.DATABASES.get("default", {})
    engine_raw = db_settings.get("ENGINE", "").lower()
    is_sqlite = "sqlite" in engine_raw
    is_mysql = "mysql" in engine_raw

    db_info = {
        "engine_label": "SQLite 3" if is_sqlite else ("MySQL" if is_mysql else engine_raw),
        "engine_code": "sqlite" if is_sqlite else ("mysql" if is_mysql else "unknown"),
        "database_name": db_settings.get("NAME", ""),
        "host": db_settings.get("HOST", "127.0.0.1") or "127.0.0.1",
        "port": db_settings.get("PORT", "") or (3306 if is_mysql else ""),
        "user": db_settings.get("USER", ""),
    }

    # Verify mysqldump binary status
    mysql_bin = cfg.get("mysqldump_bin_dir", DEFAULT_MYSQLDUMP_DIR)
    mysqldump_found = False
    candidates = [
        os.path.join(mysql_bin, "mysqldump.exe"),
        mysql_bin if mysql_bin.lower().endswith(".exe") else None,
        os.path.join(DEFAULT_MYSQLDUMP_DIR, "mysqldump.exe"),
        shutil.which("mysqldump"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            mysqldump_found = True
            break

    # Verify backup folder
    backup_dir = cfg.get("backup_dir", DEFAULT_BACKUP_DIR)
    backup_dir_writable = False
    try:
        os.makedirs(backup_dir, exist_ok=True)
        test_file = os.path.join(backup_dir, ".test_write")
        with open(test_file, "w") as f:
            f.write("ok")
        os.remove(test_file)
        backup_dir_writable = True
    except Exception:
        backup_dir_writable = False

    # Get drive space if possible
    free_space_display = "Unknown"
    try:
        drive_path = os.path.splitdrive(os.path.abspath(backup_dir))[0] or "/"
        total, used, free = shutil.disk_usage(drive_path)
        free_space_display = f"{format_file_size(free)} free of {format_file_size(total)}"
    except Exception:
        pass

    backups = get_existing_backups(backup_dir)

    context = {
        "cfg": cfg,
        "db_info": db_info,
        "mysqldump_found": mysqldump_found,
        "backup_dir_writable": backup_dir_writable,
        "free_space_display": free_space_display,
        "backups": backups,
        "total_backups_count": len(backups),
    }
    return render(request, "myglobal/data_backup.html", context)


@login_required
@require_http_methods(["POST"])
def execute_backup(request):
    """
    Trigger immediate database backup via POST.
    Accepts optional JSON payload with overridden paths:
    { "backup_dir": "...", "mysqldump_bin_dir": "..." }
    """
    backup_dir = None
    mysql_bin = None
    try:
        if request.body:
            body = json.loads(request.body)
            backup_dir = body.get("backup_dir")
            mysql_bin = body.get("mysqldump_bin_dir")
    except Exception:
        pass

    result = perform_database_backup(
        destination_dir=backup_dir,
        mysqldump_bin_dir=mysql_bin,
    )

    status_code = 200 if result["success"] else 400
    return JsonResponse(result, status=status_code)


@login_required
@require_http_methods(["POST"])
def execute_restore(request):
    """
    Restore database from selected backup archive via POST.
    JSON payload: { "filename": "alphapos_backup_sqlite_...zip" }
    """
    try:
        body = json.loads(request.body)
        filename = body.get("filename", "")
    except Exception:
        return JsonResponse({"success": False, "error": "Invalid request body."}, status=400)

    if not filename:
        return JsonResponse({"success": False, "error": "No backup file specified."}, status=400)

    result = perform_database_restore(filename)
    status_code = 200 if result["success"] else 400
    return JsonResponse(result, status=status_code)


@login_required
@require_http_methods(["GET"])
def list_backups_api(request):
    """Return JSON list of existing backups."""
    cfg = get_backup_config()
    backups = get_existing_backups(cfg.get("backup_dir"))
    return JsonResponse({"ok": True, "backups": backups})


@login_required
@require_http_methods(["GET"])
def download_backup_file(request, filename):
    """
    Download a generated ZIP backup file.
    Secured against path-traversal attacks by strictly using os.path.basename.
    """
    safe_filename = os.path.basename(filename)
    if not safe_filename.lower().endswith(".zip"):
        raise Http404("Invalid file format.")

    cfg = get_backup_config()
    target_dir = cfg.get("backup_dir", DEFAULT_BACKUP_DIR)
    file_path = os.path.join(target_dir, safe_filename)

    if not os.path.isfile(file_path):
        # Also check local fallback
        fallback = os.path.join(settings.BASE_DIR, "backups", safe_filename)
        if os.path.isfile(fallback):
            file_path = fallback
        else:
            raise Http404("Backup file not found.")

    try:
        with open(file_path, "rb") as f:
            response = HttpResponse(f.read(), content_type="application/zip")
            response["Content-Disposition"] = f'attachment; filename="{safe_filename}"'
            response["Content-Length"] = os.path.getsize(file_path)
            return response
    except Exception as exc:
        logger.error("Download failed for %r: %s", file_path, exc)
        raise Http404("File could not be read.")


@login_required
@require_http_methods(["POST"])
def delete_backup_file(request):
    """Delete a backup zip file from destination folder."""
    try:
        body = json.loads(request.body)
        filename = body.get("filename", "")
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid request body."}, status=400)

    safe_filename = os.path.basename(filename)
    if not safe_filename or not safe_filename.lower().endswith(".zip"):
        return JsonResponse({"ok": False, "error": "Invalid filename."}, status=400)

    cfg = get_backup_config()
    target_dir = cfg.get("backup_dir", DEFAULT_BACKUP_DIR)
    file_path = os.path.join(target_dir, safe_filename)

    if not os.path.isfile(file_path):
        return JsonResponse({"ok": False, "error": "File does not exist."}, status=404)

    try:
        os.remove(file_path)
        return JsonResponse({"ok": True, "message": f"Backup '{safe_filename}' deleted successfully."})
    except Exception as exc:
        logger.error("Delete failed for %r: %s", file_path, exc)
        return JsonResponse({"ok": False, "error": f"Failed to delete file: {str(exc)}"}, status=500)


@login_required
@require_http_methods(["POST"])
def save_settings_api(request):
    """Save user-customized paths to backup_config.json."""
    try:
        body = json.loads(request.body)
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    backup_dir = (body.get("backup_dir") or "").strip()
    mysqldump_bin_dir = (body.get("mysqldump_bin_dir") or "").strip()
    sqlite_bin_dir = (body.get("sqlite_bin_dir") or "").strip()

    if not backup_dir:
        return JsonResponse({"ok": False, "error": "Backup directory path cannot be empty."}, status=400)

    new_cfg = {
        "backup_dir": backup_dir,
        "mysqldump_bin_dir": mysqldump_bin_dir or DEFAULT_MYSQLDUMP_DIR,
        "sqlite_bin_dir": sqlite_bin_dir or DEFAULT_SQLITE_DIR,
    }

    try:
        save_backup_config(new_cfg)
        # Test creation of directory
        os.makedirs(backup_dir, exist_ok=True)
        return JsonResponse({"ok": True, "message": "Backup settings saved successfully.", "cfg": new_cfg})
    except Exception as exc:
        return JsonResponse({"ok": False, "error": f"Failed to save settings: {str(exc)}"}, status=500)


@login_required
@require_http_methods(["POST"])
def test_paths_api(request):
    """Test if configured paths are valid, writable, and binaries exist."""
    try:
        body = json.loads(request.body)
    except Exception:
        body = {}

    cfg = get_backup_config()
    backup_dir = (body.get("backup_dir") or cfg.get("backup_dir", DEFAULT_BACKUP_DIR)).strip()
    mysql_bin = (body.get("mysqldump_bin_dir") or cfg.get("mysqldump_bin_dir", DEFAULT_MYSQLDUMP_DIR)).strip()

    # 1. Test backup dir writability
    dir_ok = False
    dir_error = None
    try:
        os.makedirs(backup_dir, exist_ok=True)
        test_file = os.path.join(backup_dir, ".test_write_probe")
        with open(test_file, "w") as f:
            f.write("probe")
        os.remove(test_file)
        dir_ok = True
    except Exception as exc:
        dir_error = str(exc)

    # 2. Test mysqldump binary
    mysql_ok = False
    resolved_mysqldump = None
    candidates = [
        os.path.join(mysql_bin, "mysqldump.exe"),
        os.path.join(mysql_bin, "mysqldump"),
        mysql_bin if mysql_bin.lower().endswith("mysqldump.exe") else None,
        os.path.join(DEFAULT_MYSQLDUMP_DIR, "mysqldump.exe"),
        shutil.which("mysqldump"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            mysql_ok = True
            resolved_mysqldump = c
            break

    return JsonResponse({
        "ok": True,
        "backup_dir": {
            "path": backup_dir,
            "writable": dir_ok,
            "error": dir_error,
        },
        "mysqldump": {
            "path": mysql_bin,
            "found": mysql_ok,
            "resolved_executable": resolved_mysqldump,
        },
    })

