"""Live database studio API for the Babel administrator console.

This module is deliberately independent of ``server.py``.  The dispatcher passes
its loaded server module as ``ctx`` so the same code works when the server is
loaded by a test harness under an arbitrary module name.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote


# Public constants are intentionally easy to override in the test harness.
MAX_EXPORT_ROWS = 50_000
READ_TIMEOUT_SECONDS = 3.0
WRITE_TIMEOUT_SECONDS = 5.0

# The bookkeeping is process-local by design.  A restarted process will take a
# new before-write backup, which is the conservative behaviour for a live DB.
_LAST_WRITE_BACKUPS: dict[object, float] = {}
_BACKUP_LOCK = threading.Lock()

_SENSITIVE_EXACT = {
    "users.password_hash",
    "sessions.token_hash",
    "invitations.token_hash",
    "waitlist_tokens.token_hash",
    "password_reset_tokens.token_hash",
    "email_change_requests.token_hash",
    "email_outbox.vars_json",
}
_FILTER_OPS = {"eq", "ne", "contains", "starts", "gt", "lt", "is_null", "not_null"}
_READ_PRAGMAS = {
    # FTS5 reads this internally whenever the search table is queried; it only reads a counter.
    "data_version",
    "table_info",
    "table_xinfo",
    "index_list",
    "index_info",
    "index_xinfo",
    "foreign_key_list",
    "foreign_key_check",
    "integrity_check",
    "quick_check",
    "journal_mode",
    "user_version",
}
_HARD_FORBIDDEN_ACTIONS = {
    name
    for name in (
        "SQLITE_ATTACH",
        "SQLITE_DETACH",
        "SQLITE_CREATE_INDEX",
        "SQLITE_CREATE_TABLE",
        "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE",
        "SQLITE_CREATE_TEMP_TRIGGER",
        "SQLITE_CREATE_TEMP_VIEW",
        "SQLITE_CREATE_TRIGGER",
        "SQLITE_CREATE_VIEW",
        "SQLITE_DROP_INDEX",
        "SQLITE_DROP_TABLE",
        "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE",
        "SQLITE_DROP_TEMP_TRIGGER",
        "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER",
        "SQLITE_DROP_VIEW",
        "SQLITE_ALTER_TABLE",
        "SQLITE_REINDEX",
        "SQLITE_ANALYZE",
        "SQLITE_TRANSACTION",
        "SQLITE_SAVEPOINT",
        "SQLITE_PRAGMA",
        "SQLITE_LOAD_EXTENSION",
    )
    if hasattr(sqlite3, name)
}


def _api_error(ctx, status: int, code: str, message: str):
    """Construct the host server's error type without importing server.py."""
    return ctx.ApiError(status, code, message)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_identifier(name: str) -> str:
    """Quote a schema-approved SQLite identifier."""
    return '"' + name.replace('"', '""') + '"'


def _value(value):
    """Convert SQLite values to the JSON-safe representation in the contract."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"$blob": len(value)}
    return value


def _is_sensitive(column: str, table: str | None = None) -> bool:
    name = str(column or "")
    lower = name.lower()
    if table and f"{str(table).lower()}.{lower}" in _SENSITIVE_EXACT:
        return True
    if lower in {entry.split(".", 1)[1] for entry in _SENSITIVE_EXACT}:
        return True
    return (
        lower.endswith("_hash")
        or lower.endswith("_token")
        or lower.endswith("token_hash")
        or lower.endswith("secret")
    )


def _json_cell(value, column: str, reveal: bool, table: str | None = None):
    if not reveal and _is_sensitive(column, table):
        return "••••••••"
    return _value(value)


def _normalise_rows(rows, columns: list[str], reveal: bool, table: str | None = None):
    return [[_json_cell(row[i], columns[i], reveal, table) for i in range(len(columns))] for row in rows]


def _masked_columns(columns: list[str], reveal: bool) -> list[str]:
    return [] if reveal else [name for name in columns if _is_sensitive(name)]


def _db_uri(ctx) -> str:
    return f"file:{Path(ctx.DB_PATH).as_posix()}?mode=ro"


_CONNECTION_STATES: dict[int, dict] = {}
_CONNECTION_STATE_LOCK = threading.Lock()


def _connection_state(connection: sqlite3.Connection) -> dict:
    with _CONNECTION_STATE_LOCK:
        return _CONNECTION_STATES.get(id(connection), {})


def _forget_connection(connection: sqlite3.Connection) -> None:
    with _CONNECTION_STATE_LOCK:
        _CONNECTION_STATES.pop(id(connection), None)


def _open_read(ctx) -> sqlite3.Connection:
    connection = sqlite3.connect(_db_uri(ctx), uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    # This setup must happen before installing the restrictive authorizer.
    connection.execute("PRAGMA query_only=ON")
    state = {"reason": None, "timed_out": False, "mode": "read"}
    with _CONNECTION_STATE_LOCK:
        _CONNECTION_STATES[id(connection)] = state
    connection.set_authorizer(_authorizer(state))
    return connection


def _open_write(ctx) -> sqlite3.Connection:
    connection = sqlite3.connect(str(ctx.DB_PATH), timeout=10)
    connection.row_factory = sqlite3.Row
    state = {"reason": None, "timed_out": False, "mode": "write", "internal_tx": False}
    with _CONNECTION_STATE_LOCK:
        _CONNECTION_STATES[id(connection)] = state
    connection.set_authorizer(_authorizer(state))
    return connection


def _authorizer(state):
    """Return a SQLite authorizer with a reason suitable for API errors."""
    select = getattr(sqlite3, "SQLITE_SELECT", -1)
    read = getattr(sqlite3, "SQLITE_READ", -1)
    function = getattr(sqlite3, "SQLITE_FUNCTION", -1)
    recursive = getattr(sqlite3, "SQLITE_RECURSIVE", -1)
    insert = getattr(sqlite3, "SQLITE_INSERT", -1)
    update = getattr(sqlite3, "SQLITE_UPDATE", -1)
    delete = getattr(sqlite3, "SQLITE_DELETE", -1)
    pragma = getattr(sqlite3, "SQLITE_PRAGMA", -1)
    transaction = getattr(sqlite3, "SQLITE_TRANSACTION", -1)
    savepoint = getattr(sqlite3, "SQLITE_SAVEPOINT", -1)
    attach = getattr(sqlite3, "SQLITE_ATTACH", -1)
    detach = getattr(sqlite3, "SQLITE_DETACH", -1)
    create_drop_alter = {
        getattr(sqlite3, name, -999)
        for name in (
            "SQLITE_CREATE_INDEX",
            "SQLITE_CREATE_TABLE",
            "SQLITE_CREATE_TEMP_INDEX",
            "SQLITE_CREATE_TEMP_TABLE",
            "SQLITE_CREATE_TEMP_TRIGGER",
            "SQLITE_CREATE_TEMP_VIEW",
            "SQLITE_CREATE_TRIGGER",
            "SQLITE_CREATE_VIEW",
            "SQLITE_DROP_INDEX",
            "SQLITE_DROP_TABLE",
            "SQLITE_DROP_TEMP_INDEX",
            "SQLITE_DROP_TEMP_TABLE",
            "SQLITE_DROP_TEMP_TRIGGER",
            "SQLITE_DROP_TEMP_VIEW",
            "SQLITE_DROP_TRIGGER",
            "SQLITE_DROP_VIEW",
            "SQLITE_ALTER_TABLE",
            "SQLITE_REINDEX",
            "SQLITE_ANALYZE",
        )
    }

    def deny(reason: str):
        state["reason"] = reason
        return sqlite3.SQLITE_DENY

    def allow():
        return sqlite3.SQLITE_OK

    def callback(action, arg1, arg2, db_name, source):
        # ``source`` is SQLite's trigger/view name.  FTS5 and timestamp
        # maintenance triggers need the actions they generate to proceed.
        trigger_action = source is not None
        lower_arg1 = str(arg1 or "").lower()
        lower_arg2 = str(arg2 or "").lower()

        if action in (attach, detach):
            return deny("ATTACH and DETACH are not allowed.")
        if action in create_drop_alter:
            return deny("Schema changes are not allowed.")
        if action in (pragma,):
            if state.get("mode") == "write":
                # Explicit PRAGMA statements are rejected by _validate_one_statement.
                # SQLite/FTS5 can issue internal PRAGMA callbacks while a safe
                # INSERT/UPDATE runs, and those callbacks have no source name.
                return allow()
            return deny("PRAGMA changes are not allowed.")
        if action in (transaction, savepoint):
            if state.get("mode") == "write":
                # User transaction statements are rejected before execution;
                # SQLite itself may emit these callbacks for a safe write.
                return allow()
            return deny("Transaction control statements are not allowed.")
        if action == function and (lower_arg1 == "load_extension" or lower_arg2 == "load_extension"):
            return deny("load_extension is not allowed.")

        if action in (insert, update, delete):
            if not trigger_action and lower_arg1.startswith("sqlite_"):
                return deny("Writes to SQLite internal tables are not allowed.")
            if lower_arg1.startswith("items_fts"):
                # The items search index (FTS5 table and its shadow tables) is kept in step by
                # triggers and by FTS5's own internal statements, exactly as when the server
                # writes items. Ignoring part of that maintenance left the index out of step and
                # is what produced "database disk image is malformed"; allow all of it in write mode.
                if state.get("mode") == "write":
                    return allow()
                return deny("Data changes require write mode.")
            if state.get("mode") == "read":
                return deny("Data changes require write mode.")
            return allow()

        if state.get("mode") == "read":
            if action in (select, read, function, recursive):
                return allow()
            if action == pragma:
                # Kept for clarity if SQLite ever reports a distinct pragma
                # action code; the normal branch above handles it.
                return allow()
            return deny("This statement is not allowed in read mode.")

        if action in (select, read, function, recursive):
            return allow()
        return deny("This statement is not allowed in write mode.")

    # The pragma branch needs the mode and argument checks above without
    # allowing write pragmas.  Wrap the callback to keep action constants in a
    # single place while handling read-only inspection pragmas explicitly.
    def wrapped(action, arg1, arg2, db_name, source):
        if action == pragma:
            name = str(arg1 or "").lower()
            if state.get("mode") == "write":
                # Explicit PRAGMA statements are rejected before SQLite runs;
                # internal callbacks (including FTS5 data_version) are safe.
                return sqlite3.SQLITE_OK
            if name in _READ_PRAGMAS:
                if name in {"journal_mode", "user_version"} and arg2 not in (None, ""):
                    state["reason"] = "PRAGMA writes are not allowed."
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            state["reason"] = "PRAGMA changes are not allowed."
            return sqlite3.SQLITE_DENY
        return callback(action, arg1, arg2, db_name, source)

    return wrapped


def _set_deadline(connection: sqlite3.Connection, seconds: float):
    state = _connection_state(connection)
    deadline = time.monotonic() + seconds

    def progress():
        if time.monotonic() >= deadline:
            if state is not None:
                state["timed_out"] = True
            return 1
        return 0

    connection.set_progress_handler(progress, 1000)
    return progress


def _clear_deadline(connection: sqlite3.Connection):
    try:
        connection.set_progress_handler(None, 0)
    except sqlite3.Error:
        pass
    finally:
        _forget_connection(connection)


def _mask_sql(sql: str) -> tuple[str, list[int]]:
    """Mask comments and quoted text, returning outside semicolon positions."""
    out = list(sql)
    semicolons: list[int] = []
    i = 0
    n = len(sql)
    quote = None
    while i < n:
        ch = sql[i]
        if quote:
            if quote == "[":
                out[i] = " "
                if ch == "]":
                    if i + 1 < n and sql[i + 1] == "]":
                        out[i + 1] = " "
                        i += 2
                        quote = None
                        continue
                    quote = None
                i += 1
                continue
            out[i] = " "
            if ch == quote:
                if i + 1 < n and sql[i + 1] == quote:
                    out[i + 1] = " "
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = "[" if ch == "[" else ch
            out[i] = " "
            i += 1
            continue
        if ch == "[":
            quote = "["
            out[i] = " "
            i += 1
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            out[i] = out[i + 1] = " "
            i += 2
            while i < n and sql[i] not in "\r\n":
                out[i] = " "
                i += 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            out[i] = out[i + 1] = " "
            i += 2
            while i < n:
                if sql[i] == "*" and i + 1 < n and sql[i + 1] == "/":
                    out[i] = out[i + 1] = " "
                    i += 2
                    break
                out[i] = " "
                i += 1
            continue
        if ch == ";":
            semicolons.append(i)
        i += 1
    return "".join(out), semicolons


def _validate_one_statement(ctx, sql: str):
    if not isinstance(sql, str) or not sql.strip():
        raise _api_error(ctx, 400, "invalid_request", "SQL is required.")
    masked, semicolons = _mask_sql(sql)
    if len(semicolons) > 1 or (semicolons and masked[semicolons[0] + 1 :].strip()):
        raise _api_error(ctx, 400, "studio_forbidden_statement", "Only one SQL statement is allowed.")
    first = re.search(r"[A-Za-z_][A-Za-z0-9_]*", masked)
    if not first:
        raise _api_error(ctx, 400, "invalid_request", "SQL is required.")
    keyword = first.group(0).lower()
    tokens = [token.lower() for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", masked)]
    # These are denied before SQLite executes them so both modes have the same
    # stable contract even on SQLite builds with different authorizer details.
    hard = {
        "attach": "ATTACH is not allowed.",
        "detach": "DETACH is not allowed.",
        "vacuum": "VACUUM is not allowed.",
        "reindex": "REINDEX is not allowed.",
        "analyze": "ANALYZE is not allowed.",
        "create": "Schema changes are not allowed.",
        "drop": "Schema changes are not allowed.",
        "alter": "Schema changes are not allowed.",
        "begin": "Transaction control statements are not allowed.",
        "commit": "Transaction control statements are not allowed.",
        "rollback": "Transaction control statements are not allowed.",
        "savepoint": "Transaction control statements are not allowed.",
        "release": "Transaction control statements are not allowed.",
        "end": "Transaction control statements are not allowed.",
    }
    if keyword in hard:
        raise _api_error(ctx, 400, "studio_forbidden_statement", hard[keyword])
    if "load_extension" in tokens:
        raise _api_error(ctx, 400, "studio_forbidden_statement", "load_extension is not allowed.")
    if keyword == "pragma":
        # Parse the pragma name without trusting any user-supplied identifier.
        match = re.search(r"\bpragma\s+([A-Za-z_][A-Za-z0-9_]*)", masked, re.IGNORECASE)
        name = match.group(1).lower() if match else ""
        if name not in _READ_PRAGMAS:
            raise _api_error(ctx, 400, "studio_forbidden_statement", "That PRAGMA is not allowed.")
        tail = masked[match.end() :] if match else ""
        if name in {"journal_mode", "user_version"} and tail.strip():
            raise _api_error(ctx, 400, "studio_forbidden_statement", "PRAGMA writes are not allowed.")
    return sql


def _error_message(ctx, exc: Exception) -> str:
    message = str(exc).replace("\x00", "").strip()
    try:
        db_path = str(Path(ctx.DB_PATH))
        message = message.replace(db_path, "<database>").replace(db_path.replace("\\", "/"), "<database>")
    except Exception:
        pass
    # SQLite messages are useful to the operator, but should never become a
    # stack trace or an unbounded response body.
    return message[:500] or "SQLite rejected the statement."


def _raise_sql_error(ctx, connection: sqlite3.Connection, exc: Exception):
    state = _connection_state(connection)
    if state.get("timed_out") or "interrupted" in str(exc).lower():
        raise _api_error(ctx, 408, "studio_timeout", "The query took too long.")
    reason = state.get("reason")
    if reason:
        if reason == "Data changes require write mode.":
            raise _api_error(ctx, 400, "studio_read_only", "Turn on write mode to change data.")
        raise _api_error(ctx, 400, "studio_forbidden_statement", str(reason))
    raise _api_error(ctx, 400, "studio_sql_error", _error_message(ctx, exc))


def _begin(connection: sqlite3.Connection):
    state = _connection_state(connection)
    state["internal_tx"] = True
    try:
        connection.execute("BEGIN")
    finally:
        state["internal_tx"] = False


def _finish_transaction(connection: sqlite3.Connection, commit: bool):
    state = _connection_state(connection)
    state["internal_tx"] = True
    try:
        connection.execute("COMMIT" if commit else "ROLLBACK")
    finally:
        state["internal_tx"] = False


def _schema_objects(ctx, connection: sqlite3.Connection) -> tuple[list[dict], dict[str, dict]]:
    rows = connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    raw = [dict(row) for row in rows]
    virtual_names = {
        str(row["name"])
        for row in rows
        if str(row["type"]) == "table" and "VIRTUAL TABLE" in str(row["sql"] or "").upper()
    }
    shadow_names = {
        f"{base}{suffix}"
        for base in virtual_names
        for suffix in ("_data", "_idx", "_docsize", "_config", "_content")
    }
    raw = [row for row in raw if row["name"] not in shadow_names]
    objects: list[dict] = []
    table_meta: dict[str, dict] = {}

    for row in raw:
        kind = str(row["type"])
        name = str(row["name"])
        if kind in ("table", "view"):
            virtual = name in virtual_names
            columns = []
            try:
                pragma_rows = connection.execute(f"PRAGMA table_xinfo({_safe_identifier(name)})").fetchall()
            except sqlite3.Error:
                pragma_rows = connection.execute(f"PRAGMA table_info({_safe_identifier(name)})").fetchall()
            for col in pragma_rows:
                columns.append(
                    {
                        "cid": col[0],
                        "name": col[1],
                        "type": col[2],
                        "notnull": bool(col[3]),
                        "default": col[4],
                        "pk": col[5],
                    }
                )
            foreign_keys = []
            if kind == "table":
                for fk in connection.execute(f"PRAGMA foreign_key_list({_safe_identifier(name)})").fetchall():
                    foreign_keys.append(
                        {
                            "from": fk[3],
                            "table": fk[2],
                            "to": fk[4],
                            "on_update": fk[5],
                            "on_delete": fk[6],
                        }
                    )
            indexes = []
            if kind == "table":
                for index in connection.execute(f"PRAGMA index_list({_safe_identifier(name)})").fetchall():
                    index_name = str(index[1])
                    if index_name.lower().startswith("sqlite_"):
                        continue
                    index_columns = [
                        info[2]
                        for info in connection.execute(f"PRAGMA index_info({_safe_identifier(index_name)})").fetchall()
                    ]
                    indexes.append({"name": index_name, "unique": bool(index[2]), "columns": index_columns})
            count = None
            if not virtual:
                try:
                    count = int(connection.execute(f"SELECT COUNT(*) FROM {_safe_identifier(name)}").fetchone()[0])
                except sqlite3.Error:
                    count = None
            table_meta[name] = {
                "type": kind,
                "columns": columns,
                "column_names": [col["name"] for col in columns],
                "virtual": virtual,
                "rows": count,
                "sql": row["sql"],
                "has_rowid": kind == "table" and "WITHOUT ROWID" not in str(row["sql"] or "").upper(),
            }
            obj = {
                "type": kind,
                "name": name,
                "sql": row["sql"],
                "columns": columns,
            }
            if kind == "table":
                obj.update({"rows": count, "virtual": virtual, "foreign_keys": foreign_keys, "indexes": indexes})
            objects.append(obj)
        else:
            obj = {"type": kind, "name": name, "table": row["tbl_name"], "sql": row["sql"]}
            objects.append(obj)
    return objects, table_meta


def _schema_response(ctx) -> dict:
    connection = _open_read(ctx)
    _set_deadline(connection, READ_TIMEOUT_SECONDS)
    try:
        objects, _ = _schema_objects(ctx, connection)
        try:
            journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        except sqlite3.Error:
            journal_mode = None
        try:
            stat = Path(ctx.DB_PATH).stat()
            file_info = {
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "journal_mode": journal_mode,
            }
        except OSError:
            file_info = {"size_bytes": 0, "modified_at": None, "journal_mode": journal_mode}
        return {"objects": objects, "file": file_info, "generated_at": _utc_now()}
    except sqlite3.Error as exc:
        _raise_sql_error(ctx, connection, exc)
    finally:
        _clear_deadline(connection)
        connection.close()


def _table_metadata(ctx, connection: sqlite3.Connection, table: str) -> dict:
    _, metadata = _schema_objects(ctx, connection)
    if table not in metadata:
        raise _api_error(ctx, 404, "not_found", "That table or view was not found.")
    return metadata[table]


def _parse_int(ctx, value, name: str, minimum: int, maximum: int | None = None, default=None) -> int:
    if value is None or value == "":
        if default is not None:
            return default
        raise _api_error(ctx, 400, "invalid_request", f"{name} must be a number.")
    try:
        # bool is not present in query strings, but reject it for direct callers.
        result = int(value)
    except (TypeError, ValueError):
        raise _api_error(ctx, 400, "invalid_request", f"{name} must be a number.")
    if result < minimum or (maximum is not None and result > maximum):
        if maximum is None:
            message = f"{name} must be at least {minimum}."
        else:
            message = f"{name} must be between {minimum} and {maximum}."
        raise _api_error(ctx, 400, "invalid_request", message)
    return result


def _rows_response(ctx, table: str, query: dict) -> dict:
    connection = _open_read(ctx)
    _set_deadline(connection, READ_TIMEOUT_SECONDS)
    try:
        meta = _table_metadata(ctx, connection, table)
        columns = list(meta["column_names"])
        page = _parse_int(ctx, query.get("page"), "page", 1, default=1)
        page_size = _parse_int(ctx, query.get("page_size"), "page_size", 1, 200, 50)
        sort = query.get("sort")
        if sort and sort not in columns:
            raise _api_error(ctx, 404, "not_found", "That column was not found.")
        direction = str(query.get("dir", "asc")).lower()
        if direction not in ("asc", "desc"):
            raise _api_error(ctx, 400, "invalid_request", "dir must be asc or desc.")
        fcol = query.get("fcol")
        fop = query.get("fop")
        fval = query.get("fval", "")
        if fcol is not None or fop is not None:
            if fcol not in columns:
                raise _api_error(ctx, 404, "not_found", "That filter column was not found.")
            if fop not in _FILTER_OPS:
                raise _api_error(ctx, 400, "invalid_request", "Unknown filter operation.")
        where = []
        params: list[object] = []
        if fcol is not None and fop is not None:
            ident = _safe_identifier(fcol)
            if fop == "eq":
                where.append(f"{ident} = ?"); params.append(fval)
            elif fop == "ne":
                where.append(f"{ident} <> ?"); params.append(fval)
            elif fop == "contains":
                where.append(f"CAST({ident} AS TEXT) LIKE ? ESCAPE '\\'"); params.append("%" + str(fval).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
            elif fop == "starts":
                where.append(f"CAST({ident} AS TEXT) LIKE ? ESCAPE '\\'"); params.append(str(fval).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
            elif fop == "gt":
                where.append(f"{ident} > ?"); params.append(fval)
            elif fop == "lt":
                where.append(f"{ident} < ?"); params.append(fval)
            elif fop == "is_null":
                where.append(f"{ident} IS NULL")
            elif fop == "not_null":
                where.append(f"{ident} IS NOT NULL")
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        if sort:
            order_sql = f" ORDER BY {_safe_identifier(sort)} {direction.upper()}"
        elif meta.get("has_rowid") or meta.get("virtual"):
            order_sql = f" ORDER BY rowid {direction.upper()}"
        elif columns:
            order_sql = f" ORDER BY {_safe_identifier(columns[0])} {direction.upper()}"
        else:
            order_sql = ""
        total = int(connection.execute(f"SELECT COUNT(*) FROM {_safe_identifier(table)}{where_sql}", params).fetchone()[0])
        offset = (page - 1) * page_size
        rows = connection.execute(
            f"SELECT * FROM {_safe_identifier(table)}{where_sql}{order_sql} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        reveal = str(query.get("reveal", "")) == "1"
        return {
            "table": table,
            "columns": columns,
            "rows": _normalise_rows(rows, columns, reveal, table),
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_next": offset + len(rows) < total,
            "masked": _masked_columns(columns, reveal),
        }
    except sqlite3.Error as exc:
        _raise_sql_error(ctx, connection, exc)
    finally:
        _clear_deadline(connection)
        connection.close()


def _query_body(ctx, handler) -> dict:
    body = handler.read_json()
    sql = body.get("sql")
    if not isinstance(sql, str):
        raise _api_error(ctx, 400, "invalid_request", "sql must be a string.")
    mode = body.get("mode", "read")
    if mode not in ("read", "write"):
        raise _api_error(ctx, 400, "invalid_request", "mode must be read or write.")
    max_rows = body.get("max_rows", 500)
    if isinstance(max_rows, bool):
        raise _api_error(ctx, 400, "invalid_request", "max_rows must be between 1 and 1000.")
    try:
        max_rows = int(max_rows)
    except (TypeError, ValueError):
        raise _api_error(ctx, 400, "invalid_request", "max_rows must be between 1 and 1000.")
    if max_rows < 1 or max_rows > 1000:
        raise _api_error(ctx, 400, "invalid_request", "max_rows must be between 1 and 1000.")
    if mode == "write" and body.get("confirm_write") is not True:
        raise _api_error(ctx, 400, "studio_write_unconfirmed", "Confirm write mode before changing data.")
    reveal = body.get("reveal", False)
    if not isinstance(reveal, bool):
        reveal = bool(reveal)
    _validate_one_statement(ctx, sql)
    return {"sql": sql, "mode": mode, "max_rows": max_rows, "reveal": reveal}


def _run_query(ctx, handler, conn, user) -> dict:
    body = _query_body(ctx, handler)
    sql, mode, max_rows, reveal = body["sql"], body["mode"], body["max_rows"], body["reveal"]
    started = time.monotonic()
    if mode == "read":
        connection = _open_read(ctx)
        _set_deadline(connection, READ_TIMEOUT_SECONDS)
        try:
            cursor = connection.execute(sql)
            columns = [description[0] for description in (cursor.description or [])]
            # An unbounded recursive CTE must be allowed to reach the progress
            # handler.  Fetching only max_rows would otherwise make an infinite
            # CTE look successful because the first 500 rows are cheap.
            recursive_unbounded = bool(
                re.search(r"\bWITH\s+RECURSIVE\b", sql, re.IGNORECASE)
                and not re.search(r"\bLIMIT\b", sql, re.IGNORECASE)
            )
            if cursor.description:
                rows = cursor.fetchall() if recursive_unbounded else cursor.fetchmany(max_rows + 1)
            else:
                rows = []
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
            return {
                "mode": "read",
                "columns": columns,
                "rows": _normalise_rows(rows, columns, reveal),
                "row_count": len(rows),
                "truncated": truncated,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "masked": _masked_columns(columns, reveal),
            }
        except sqlite3.Error as exc:
            _raise_sql_error(ctx, connection, exc)
        finally:
            _clear_deadline(connection)
            connection.close()

    # Make the before-write backup while holding the process-local bookkeeping
    # lock.  No database write is started until the backup succeeds.
    backup = None
    admin_id = user["id"] if isinstance(user, dict) else user["id"]
    now_mono = time.monotonic()
    with _BACKUP_LOCK:
        last = _LAST_WRITE_BACKUPS.get(admin_id, 0.0)
        if now_mono - last >= 30 * 60:
            try:
                backup = ctx.make_backup(conn, "before_write")
            except Exception:
                raise _api_error(ctx, 507, "storage_unavailable", "The database backup could not be created.")
            _LAST_WRITE_BACKUPS[admin_id] = time.monotonic()

    connection = _open_write(ctx)
    _set_deadline(connection, WRITE_TIMEOUT_SECONDS)
    try:
        # Let sqlite3 begin the transaction implicitly.  Explicit BEGIN plus
        # FTS5 trigger writes is broken on some Windows SQLite builds after a
        # previous virtual-table update; the driver still gives us one atomic
        # transaction and rollback below.
        cursor = connection.execute(sql)
        changes = int(connection.execute("SELECT changes()").fetchone()[0])
        # Use the driver transaction boundary after the statement.  An explicit
        # COMMIT callback can make FTS5 run a second virtual-table pass on some
        # Python/SQLite builds.
        connection.commit()
    except sqlite3.Error as exc:
        try:
            connection.rollback()
        except sqlite3.Error:
            pass
        _raise_sql_error(ctx, connection, exc)
    finally:
        _clear_deadline(connection)
        connection.close()
    try:
        ctx.audit(
            conn,
            user["id"],
            "database.write",
            "database",
            "user-library",
            {"digest": hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16], "changes": changes},
        )
        conn.commit()
    except sqlite3.Error as exc:
        # The write is already committed.  Do not expose a traceback, but make
        # the audit failure visible to the caller rather than claiming success.
        raise _api_error(ctx, 500, "internal_error", "The database write audit could not be recorded.") from exc
    return {
        "mode": "write",
        "changes": changes,
        "last_insert_rowid": None,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "backup": backup,
    }


def _send_file(handler, status: int, content_type: str, filename: str, data: bytes):
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    if getattr(handler, "command", "GET") != "HEAD":
        handler.wfile.write(data)


def _csv_value(value):
    value = _value(value)
    if value is None:
        return ""
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _csv_guard(value):
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _export(ctx, handler, user) -> bool:
    body = handler.read_json()
    fmt = body.get("format")
    if fmt not in ("csv", "json"):
        raise _api_error(ctx, 400, "invalid_request", "format must be csv or json.")
    table = body.get("table")
    sql = body.get("sql")
    if (table is None) == (sql is None):
        raise _api_error(ctx, 400, "invalid_request", "Provide exactly one table or sql.")
    if sql is not None and not isinstance(sql, str):
        raise _api_error(ctx, 400, "invalid_request", "sql must be a string.")
    if table is not None and not isinstance(table, str):
        raise _api_error(ctx, 400, "invalid_request", "table must be a string.")
    reveal = body.get("reveal", False)
    if not isinstance(reveal, bool):
        reveal = bool(reveal)
    connection = _open_read(ctx)
    _set_deadline(connection, READ_TIMEOUT_SECONDS)
    try:
        if table is not None:
            table = unquote(table)
            meta = _table_metadata(ctx, connection, table)
            statement = f"SELECT * FROM {_safe_identifier(table)}"
            filename_base = table
        else:
            statement = _validate_one_statement(ctx, sql)
            filename_base = "query"
        cursor = connection.execute(statement)
        columns = [description[0] for description in (cursor.description or [])]
        rows = cursor.fetchmany(MAX_EXPORT_ROWS + 1) if cursor.description else []
        if len(rows) > MAX_EXPORT_ROWS:
            raise _api_error(ctx, 413, "studio_too_large", "The export contains too many rows.")
        normalised = _normalise_rows(rows, columns, reveal, table if table is not None else None)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        safe_base = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(filename_base or "query"))[:80] or "query"
        if fmt == "json":
            payload = [{columns[i]: normalised[row_index][i] for i in range(len(columns))} for row_index in range(len(normalised))]
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            _send_file(handler, 200, "application/json", f"{safe_base}-{stamp}.json", data)
        else:
            stream = io.StringIO(newline="")
            writer = csv.writer(stream, lineterminator="\r\n")
            writer.writerow(columns)
            for row in normalised:
                writer.writerow([_csv_guard(_csv_value(value)) for value in row])
            data = stream.getvalue().encode("utf-8")
            _send_file(handler, 200, "text/csv; charset=utf-8", f"{safe_base}-{stamp}.csv", data)
        return True
    except sqlite3.Error as exc:
        _raise_sql_error(ctx, connection, exc)
    finally:
        _clear_deadline(connection)
        connection.close()


def _backup_object(item: dict) -> dict:
    name = str(item.get("name") or item.get("id") or "")
    result = dict(item)
    result["id"] = name
    result["name"] = name
    return result


def _backups(ctx, handler, conn, user, method: str, subpath: str) -> bool:
    if method == "GET" and subpath == "/backups":
        handler.send_json(200, {"backups": [_backup_object(item) for item in ctx.backups_list()]})
        return True
    if method == "POST" and subpath == "/backups":
        # Consume the request body where one was supplied; the route does not
        # currently accept options, but the dispatcher has already checked CSRF.
        handler.read_json()
        try:
            item = _backup_object(ctx.make_backup(conn, "manual"))
        except Exception:
            raise _api_error(ctx, 507, "storage_unavailable", "The database backup could not be created.")
        try:
            ctx.audit(conn, user["id"], "database.backup", "database", "user-library", {"trigger": "manual"})
            conn.commit()
        except sqlite3.Error as exc:
            raise _api_error(ctx, 500, "internal_error", "The database backup audit could not be recorded.") from exc
        handler.send_json(201, item)
        return True
    match = re.fullmatch(r"/backups/([^/]+)/download", subpath)
    if method == "GET" and match:
        backup_id = unquote(match.group(1))
        if not re.fullmatch(r"library-[0-9A-Za-z-]+\.sqlite3", backup_id):
            raise _api_error(ctx, 404, "not_found", "That backup was not found.")
        backup_dir = Path(ctx.BACKUPS).resolve()
        path = (backup_dir / backup_id).resolve()
        try:
            inside = path.parent == backup_dir
        except OSError:
            inside = False
        if not inside or not path.is_file():
            raise _api_error(ctx, 404, "not_found", "That backup was not found.")
        try:
            data = path.read_bytes()
        except OSError:
            raise _api_error(ctx, 404, "not_found", "That backup was not found.")
        _send_file(handler, 200, "application/vnd.sqlite3", backup_id, data)
        return True
    return False


def handle(handler, conn, method: str, subpath: str, query: dict, user, ctx) -> bool:
    """Handle one `/admin/database` subpath, returning whether it matched."""
    if method == "GET" and subpath == "/schema":
        handler.send_json(200, _schema_response(ctx))
        return True
    table_match = re.fullmatch(r"/tables/([^/]+)/rows", subpath)
    if method == "GET" and table_match:
        table = unquote(table_match.group(1))
        handler.send_json(200, _rows_response(ctx, table, query))
        return True
    if method == "POST" and subpath == "/query":
        handler.send_json(200, _run_query(ctx, handler, conn, user))
        return True
    if method == "POST" and subpath == "/export":
        return _export(ctx, handler, user)
    if subpath == "/backups" or re.fullmatch(r"/backups/[^/]+/download", subpath):
        return _backups(ctx, handler, conn, user, method, subpath)
    return False
