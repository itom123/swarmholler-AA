import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { Database, SqlJsStatic } from 'sql.js'
import wasmUrl from 'sql.js/dist/sql-wasm.wasm?url'
import { GlassActionButton, GlassButton, GlassSlideToConfirm, GlassTabs } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import Switch from '@/components/liquid-glass/controls/Switch'
import { actions, formatDate, formatSize, getState, useStore, type Backup, type State } from '@/proto/store'
import { DB } from '@/copy/studio'
import { Panel, Notice, Chip } from '@/ui/kit'
import schemaSql from './schema.sql?raw'
import { seedSql } from './seed'
import './studio.css'

const SENSITIVE = new Set(['password_hash', 'token_hash'])
const READ_PRAGMA = /^\s*pragma\s+(table_info|foreign_key_list|index_list|index_info|index_xinfo|schema_version|user_version|compile_options|journal_mode|foreign_keys|busy_timeout)\b/i
const WRITE_TYPES = new Set(['INSERT', 'UPDATE', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'BEGIN', 'COMMIT', 'ROLLBACK', 'VACUUM', 'ANALYZE', 'REINDEX'])
const ROW_LIMIT = 500

type StudioTab = 'structure' | 'browse' | 'sql' | 'backups'
type FilterOperator = '=' | '!=' | '<' | '>' | 'contains' | 'is null'
type Filter = { column: string; operator: FilterOperator; value: string }
type ObjectRow = { type: string; name: string; tblName: string; sql: string | null }
type QueryResult = { columns: string[]; values: unknown[][]; affected?: number; truncated?: boolean }
type SqlError = { title: string; detail: string; hint: string }
type LoadState = { db: Database; wasm: SqlJsStatic }

const q = (name: string) => `"${name.replaceAll('"', '""')}"`
const textValue = (value: unknown) => value === null || value === undefined ? 'NULL' : typeof value === 'object' ? JSON.stringify(value) : String(value)
const isSensitive = (column: string) => SENSITIVE.has(column.toLowerCase()) || column.toLowerCase().endsWith('_token_hash')
const mask = (column: string, value: unknown, show: boolean) => isSensitive(column) && !show && value !== null ? DB.maskedValue : textValue(value)
const isWrite = (sql: string) => {
  const stripped = sql.replace(/^\s*(?:--[^\n]*(?:\n|$)|\/\*[\s\S]*?\*\/\s*)+/g, '').trim()
  const match = /^([a-z]+)/i.exec(stripped)
  return match ? WRITE_TYPES.has(match[1].toUpperCase()) : false
}
const statementParts = (sql: string) => {
  const parts: string[] = []
  let start = 0
  let quote: string | null = null
  let lineComment = false
  let blockComment = false
  for (let i = 0; i < sql.length; i += 1) {
    const c = sql[i]
    const n = sql[i + 1]
    if (lineComment) { if (c === '\n') lineComment = false; continue }
    if (blockComment) { if (c === '*' && n === '/') { blockComment = false; i += 1 } continue }
    if (!quote && c === '-' && n === '-') { lineComment = true; i += 1; continue }
    if (!quote && c === '/' && n === '*') { blockComment = true; i += 1; continue }
    if (quote) { if (c === quote && sql[i - 1] !== '\\') { if (quote === "'" && n === "'") i += 1; else quote = null } continue }
    if (c === "'" || c === '"' || c === '`') { quote = c; continue }
    if (c === ';') { if (sql.slice(start, i).trim()) parts.push(sql.slice(start, i).trim()); start = i + 1 }
  }
  if (sql.slice(start).trim()) parts.push(sql.slice(start).trim())
  return parts
}

function firstKeyword(sql: string) {
  const clean = sql.replace(/^\s*(?:--[^\n]*(?:\n|$)|\/\*[\s\S]*?\*\/\s*)+/g, '').trim()
  const match = /^([a-z]+)/i.exec(clean)
  return match?.[1].toUpperCase() ?? ''
}

function guardStatement(sql: string, writeMode: boolean): SqlError | null {
  const statements = statementParts(sql)
  if (!statements.length) return { title: DB.errorTitle, detail: DB.statusIdle, hint: DB.errorHint }
  for (const statement of statements) {
    if (/\b(?:ATTACH|DETACH)\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenAttach, hint: DB.forbiddenHint }
    if (/\bload_extension\s*\(/i.test(statement) || /\bload_extension\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenLoadExtension, hint: DB.forbiddenHint }
    if (/\bVACUUM\s+INTO\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenVacuumInto, hint: DB.forbiddenHint }
    if (/^\s*PRAGMA\b/i.test(statement) && !READ_PRAGMA.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenPragma, hint: DB.forbiddenHint }
    const keyword = firstKeyword(statement)
    const read = keyword === 'SELECT' || keyword === 'EXPLAIN' || (keyword === 'WITH' && /\bSELECT\b/i.test(statement)) || READ_PRAGMA.test(statement)
    if (!writeMode && !read) return { title: DB.forbiddenTitle, detail: DB.readOnlyRefusal, hint: DB.forbiddenHint }
    if (writeMode && !read && !WRITE_TYPES.has(keyword)) return { title: DB.forbiddenTitle, detail: DB.unknownStatement, hint: DB.forbiddenHint }
  }
  return null
}

function valueForSql(value: unknown) {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') return value
  return String(value)
}

function stripUnsupportedFts(schema: string) {
  return schema
    .replace(/CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5\([\s\S]*?\);\s*/i, '')
    .replace(/CREATE TRIGGER IF NOT EXISTS items_fts_after_(?:insert|delete|update)[\s\S]*?END;\s*/gi, '')
}

export function DatabaseStudio() {
  const store = useStore((s: State) => s)
  const [tab, setTab] = useState<StudioTab>('structure')
  const [load, setLoad] = useState<LoadState | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [selectedTable, setSelectedTable] = useState('items')
  const [selectedObject, setSelectedObject] = useState<ObjectRow | null>(null)
  const [showSensitive, setShowSensitive] = useState(false)
  const [rowDrawer, setRowDrawer] = useState<unknown[] | null>(null)
  const [writeMode, setWriteMode] = useState(false)
  const [confirmWrite, setConfirmWrite] = useState(false)
  const [copied, setCopied] = useState(false)
  const [status, setStatus] = useState<string>(DB.statusLoading)
  const [backingUp, setBackingUp] = useState(false)
  const [backupResetKey, setBackupResetKey] = useState(0)
  const [lastBackup, setLastBackup] = useState<Backup | null>(null)
  const [backupError, setBackupError] = useState(false)
  const [ftsLoaded, setFtsLoaded] = useState(false)

  const start = useCallback(async () => {
    setLoad(null)
    setLoadError(false)
    setStatus(DB.statusLoading)
    try {
      const module = await import('sql.js')
      const wasm = await module.default({ locateFile: () => wasmUrl })
      const db = new wasm.Database()
      const cleanSchema = schemaSql.replace(/^--[^\n]*$/gm, '').replace(/PRAGMA\s+journal_mode\s*=\s*WAL;?/gi, '')
      let ftsAvailable = true
      try {
        db.run(cleanSchema)
      } catch (caught) {
        if (!/fts5/i.test(String(caught))) throw caught
        ftsAvailable = false
        db.run(stripUnsupportedFts(cleanSchema))
      }
      setFtsLoaded(ftsAvailable)
      db.run('PRAGMA foreign_keys = ON;')
      db.run(seedSql(getState()))
      setLoad({ db, wasm })
      setStatus(DB.statusReady)
    } catch {
      setLoadError(true)
      setStatus(DB.statusFailure)
    }
  }, [])

  useEffect(() => { void start(); return () => { load?.db.close() } }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { setShowSensitive(false); setWriteMode(false) }, [])

  const handleBackup = useCallback(async () => {
    if (backingUp) return
    setBackingUp(true)
    setBackupError(false)
    try {
      const backup = await actions.backupNow('manual')
      setLastBackup(backup)
      setBackupResetKey((n) => n + 1)
      setStatus(DB.statusBackup)
    } catch {
      setBackupError(true)
    } finally {
      setBackingUp(false)
    }
  }, [backingUp])

  if (loadError) return <StudioFrame><Notice tone="crit" title={DB.loadError}>{DB.loadErrorDetail}<div className="db-actions"><GlassButton onClick={() => void start()}>{DB.retry}</GlassButton></div></Notice></StudioFrame>
  if (!load) return <StudioFrame><div className="db-loading" role="status" aria-live="polite"><span className="db-spinner" aria-hidden /><h2>{DB.loading}</h2><p>{DB.loadingDetail}</p></div></StudioFrame>

  return <StudioFrame>
    {/* The admin layout supplies the page head (261216 · ADMIN / Database); the studio starts at its toolbar. */}
    <div className="db-toolbar">
      <GlassTabs aria-label={DB.tabsLabel} value={tab} onValueChange={setTab} size="md" options={[{ value: 'structure', label: DB.structure }, { value: 'browse', label: DB.browse }, { value: 'sql', label: DB.sql }, { value: 'backups', label: DB.backups }]} />
      <span className="db-scope">{DB.allDatabaseOnly}</span>
    </div>
    {tab === 'structure' && <StructureView db={load.db} ftsLoaded={ftsLoaded} selectedTable={selectedTable} selectedObject={selectedObject} onSelectTable={(name) => { setSelectedTable(name); setSelectedObject(null) }} onSelectObject={setSelectedObject} copied={copied} onCopy={async (sql) => { await navigator.clipboard?.writeText(sql); setCopied(true); setStatus(DB.statusCopied); window.setTimeout(() => setCopied(false), 1400) }} />}
    {tab === 'browse' && <BrowseView db={load.db} table={selectedTable} showSensitive={showSensitive} setShowSensitive={setShowSensitive} onTable={(name) => { setSelectedTable(name); setRowDrawer(null) }} onRow={setRowDrawer} />}
    {tab === 'sql' && <SqlView db={load.db} writeMode={writeMode} onRequestWrite={() => setConfirmWrite(true)} onStatus={setStatus} showSensitive={showSensitive} />}
    {tab === 'backups' && <BackupsView state={store} backingUp={backingUp} backupResetKey={backupResetKey} lastBackup={lastBackup} error={backupError} onBackup={handleBackup} db={load.db} showSensitive={showSensitive} />}
    {confirmWrite && <WriteDialog onClose={() => setConfirmWrite(false)} onConfirm={() => { setWriteMode(true); setConfirmWrite(false); setStatus(DB.statusReady) }} />}
    {rowDrawer && <RowDialog row={rowDrawer} showSensitive={showSensitive} onClose={() => setRowDrawer(null)} />}
    <p className="db-live" aria-live="polite">{status}</p>
  </StudioFrame>
}

function StudioFrame({ children }: { children: ReactNode }) {
  return <section className="db-studio" aria-labelledby="db-studio-title">{children}</section>
}

function ObjectList({ db, selectedTable, selectedObject, onSelectTable, onSelectObject }: { db: Database; selectedTable: string; selectedObject: ObjectRow | null; onSelectTable: (name: string) => void; onSelectObject: (object: ObjectRow) => void }) {
  const objects = useMemo(() => {
    const result = db.exec("SELECT type, name, tbl_name as tblName, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'view' THEN 1 WHEN 'index' THEN 2 ELSE 3 END, name")
    return (result[0]?.values ?? []).map((row) => ({ type: String(row[0]), name: String(row[1]), tblName: String(row[2]), sql: row[3] === null ? null : String(row[3]) })) as ObjectRow[]
  }, [db])
  const tables = objects.filter((o) => o.type === 'table' && !o.name.endsWith('_fts_data') && !o.name.endsWith('_fts_idx') && !o.name.endsWith('_fts_docsize') && !o.name.endsWith('_fts_config'))
  const search = objects.filter((o) => o.name.startsWith('items_fts'))
  const other = objects.filter((o) => o.type !== 'table')
  return <aside className="db-sidebar" aria-label={DB.schemaLabel}>
    <p className="db-side-label">{DB.tablesGroup}</p>
    <div className="db-object-list">{tables.map((object) => <ObjectButton key={object.name} object={object} selected={selectedTable === object.name && !selectedObject} onClick={() => onSelectTable(object.name)} db={db} />)}</div>
    <p className="db-side-label">{DB.viewsGroup} · {DB.indexesGroup} · {DB.triggersGroup}</p>
    <div className="db-object-list">{other.slice(0, 18).map((object) => <ObjectButton key={`${object.type}-${object.name}`} object={object} selected={selectedObject?.name === object.name} onClick={() => onSelectObject(object)} db={db} />)}</div>
    {search.length > 0 && <><p className="db-side-label">{DB.searchGroup}</p><div className="db-object-list">{search.map((object) => <ObjectButton key={object.name} object={object} selected={selectedObject?.name === object.name} onClick={() => onSelectObject(object)} db={db} />)}</div></>}
  </aside>
}

function ObjectButton({ object, selected, onClick, db }: { object: ObjectRow; selected: boolean; onClick: () => void; db: Database }) {
  const count = object.type === 'table' ? (() => { try { return Number(db.exec(`SELECT count(*) FROM ${q(object.name)}`)[0]?.values[0]?.[0] ?? 0) } catch { return 0 } })() : null
  return <button type="button" className="db-object" data-selected={selected} onClick={onClick} title={object.name}><span><strong>{object.name}</strong><small>{object.type === 'table' ? `${count} ${count === 1 ? DB.row : DB.rows}` : object.type}</small></span><span className="db-object-mark" aria-hidden>›</span></button>
}

function StructureView({ db, ftsLoaded, selectedTable, selectedObject, onSelectTable, onSelectObject, copied, onCopy }: { db: Database; ftsLoaded: boolean; selectedTable: string; selectedObject: ObjectRow | null; onSelectTable: (name: string) => void; onSelectObject: (object: ObjectRow) => void; copied: boolean; onCopy: (sql: string) => void }) {
  const selected = selectedObject ?? (() => { const row = db.exec('SELECT type, name, tbl_name, sql FROM sqlite_master WHERE type = \'table\' AND name = ?', [selectedTable])[0]?.values[0]; return row ? { type: String(row[0]), name: String(row[1]), tblName: String(row[2]), sql: row[3] ? String(row[3]) : null } : null })()
  const columns = selected?.type === 'table' ? db.exec(`PRAGMA table_info(${q(selected.name)})`)[0]?.values ?? [] : []
  const foreignKeys = selected?.type === 'table' ? db.exec(`PRAGMA foreign_key_list(${q(selected.name)})`)[0]?.values ?? [] : []
  const indexes = selected?.type === 'table' ? db.exec(`PRAGMA index_list(${q(selected.name)})`)[0]?.values ?? [] : []
  const count = selected?.type === 'table' ? Number(db.exec(`SELECT count(*) FROM ${q(selected.name)}`)[0]?.values[0]?.[0] ?? 0) : null
  return <div className="db-workspace"><ObjectList db={db} selectedTable={selectedTable} selectedObject={selectedObject} onSelectTable={onSelectTable} onSelectObject={onSelectObject} /><section className="db-main"><div className="db-section-head"><div><p className="db-kicker">{selected?.type ?? DB.structure}</p><h2>{selected?.name ?? DB.structureTitle}</h2><p>{count === null ? DB.noCreateSql : `${count} ${count === 1 ? DB.row : DB.rows}`}</p></div></div>{!ftsLoaded && <Notice tone="info">{DB.ftsNote}</Notice>}{selected?.name.startsWith('items_fts') && <Notice tone="info">{DB.ftsNote}</Notice>}<Panel title={DB.columns}><div className="db-table-scroll"><table className="db-table"><thead><tr><th>{DB.columnName}</th><th>{DB.columnType}</th><th>{DB.notNull}</th><th>{DB.defaultValue}</th><th>{DB.primaryKey}</th></tr></thead><tbody>{columns.length ? columns.map((row, index) => <tr key={index}><td className="db-mono">{textValue(row[1])}</td><td className="db-mono">{textValue(row[2]) || DB.none}</td><td className="db-mono">{Number(row[3]) ? DB.yes : DB.no}</td><td className="db-mono">{row[4] === null ? DB.none : textValue(row[4])}</td><td className="db-mono">{Number(row[5]) ? DB.yes : DB.no}</td></tr>) : <tr><td colSpan={5}>{DB.noCreateSql}</td></tr>}</tbody></table></div></Panel><div className="db-two-col"><Panel title={DB.foreignKeys}><div className="db-table-scroll"><table className="db-table"><thead><tr><th>{DB.columnName}</th><th>{DB.value}</th><th>{DB.createSql}</th></tr></thead><tbody>{foreignKeys.length ? foreignKeys.map((row, i) => <tr key={i}><td className="db-mono">{textValue(row[3])}</td><td className="db-mono">{textValue(row[2])}</td><td className="db-mono">{textValue(row[4])}</td></tr>) : <tr><td colSpan={3}>{DB.noForeignKeys}</td></tr>}</tbody></table></div></Panel><Panel title={DB.indexes}><div className="db-index-list">{indexes.length ? indexes.map((row, i) => <p key={i}><span className="db-mono">{textValue(row[1])}</span><Chip>{Number(row[2]) ? 'unique' : 'index'}</Chip></p>) : <p>{DB.noIndexes}</p>}</div></Panel></div><Panel title={DB.createSql} actions={selected?.sql ? <GlassButton size="sm" onClick={() => onCopy(selected.sql!)}>{copied ? DB.copiedSql : DB.copySql}</GlassButton> : null}><pre className="db-sql-plain" tabIndex={0}>{selected?.sql ?? DB.noCreateSql}</pre></Panel></section></div>
}

function BrowseView({ db, table, showSensitive, setShowSensitive, onTable, onRow }: { db: Database; table: string; showSensitive: boolean; setShowSensitive: (value: boolean) => void; onTable: (table: string) => void; onRow: (row: unknown[]) => void }) {
  const [pageSize, setPageSize] = useState(50)
  const [page, setPage] = useState(0)
  const [sort, setSort] = useState<{ column: string; direction: 'ASC' | 'DESC' } | null>(null)
  const [filterOpen, setFilterOpen] = useState(false)
  const [filter, setFilter] = useState<Filter | null>(null)
  const [draftFilter, setDraftFilter] = useState<Filter>({ column: '', operator: '=', value: '' })
  const [refresh, setRefresh] = useState(0)
  const [menuOpen, setMenuOpen] = useState(false)
  const data = useMemo(() => readTable(db, table, pageSize, page, sort, filter), [db, table, pageSize, page, sort, filter, refresh])
  const columns = data.columns
  const total = data.total
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const tableOptions = data.tables.map((name) => ({ value: name, label: name }))
  useEffect(() => { setPage(0); setSort(null); setFilter(null); setDraftFilter((f) => ({ ...f, column: data.columns[0] ?? '' })) }, [table, data.columns[0]])
  const exportRows = (format: 'csv' | 'json') => {
    const all = readTable(db, table, ROW_LIMIT, 0, sort, filter, ROW_LIMIT)
    const rows = all.values.map((row) => Object.fromEntries(columns.map((column, index) => [column, mask(column, row[index], showSensitive)])))
    const payload = format === 'json' ? JSON.stringify(rows, null, 2) : [columns.join(','), ...rows.map((row) => columns.map((column) => csvCell(String(row[column] ?? ''))).join(','))].join('\n')
    downloadBlob(payload, `${table}.${format}`, format === 'json' ? 'application/json' : 'text/csv;charset=utf-8')
    setMenuOpen(false)
  }
  return <div className="db-workspace db-workspace--browse"><aside className="db-sidebar db-sidebar--browse"><GlassSelect label={DB.tableLabel} value={table} onValueChange={(value) => value && onTable(value)} options={tableOptions} className="w-full" /><Switch checked={showSensitive} onChange={setShowSensitive} label={DB.sensitiveLabel} description={DB.sensitiveDescription} size="sm" /></aside><section className="db-main"><div className="db-section-head"><div><p className="db-kicker">{DB.browse}</p><h2>{table}</h2><p>{total} {total === 1 ? DB.row : DB.rows}</p></div><div className="db-actions"><GlassButton size="sm" onClick={() => setRefresh((n) => n + 1)}>{DB.refresh}</GlassButton><div className="db-export"><GlassButton size="sm" onClick={() => setMenuOpen((open) => !open)} aria-expanded={menuOpen}>{DB.export}</GlassButton>{menuOpen && <div className="db-popover" role="menu"><button type="button" onClick={() => exportRows('csv')}>{DB.exportCsv}</button><button type="button" onClick={() => exportRows('json')}>{DB.exportJson}</button></div>}</div></div></div><p className="db-lead">{DB.browseLead}</p><div className="db-browse-controls"><GlassButton size="sm" onClick={() => setFilterOpen((open) => !open)}>{DB.addFilter}</GlassButton><GlassSelect label={DB.pageSizeLabel} value={String(pageSize)} onValueChange={(value) => value && setPageSize(Number(value))} options={['25', '50', '100', '500'].map((value) => ({ value, label: value }))} className="db-page-select" /></div>{filterOpen && <div className="db-filter"><GlassSelect label={DB.filterColumn} value={draftFilter.column} onValueChange={(value) => value && setDraftFilter((f) => ({ ...f, column: value }))} options={columns.map((column) => ({ value: column, label: column }))} /><GlassSelect label={DB.filterOperator} value={draftFilter.operator} onValueChange={(value) => value && setDraftFilter((f) => ({ ...f, operator: value as FilterOperator }))} options={['=', '!=', '<', '>', 'contains', 'is null'].map((value) => ({ value, label: value }))} />{draftFilter.operator !== 'is null' && <label className="db-filter-input">{DB.filterValue}<input value={draftFilter.value} placeholder={DB.filterValuePlaceholder} onChange={(e) => setDraftFilter((f) => ({ ...f, value: e.target.value }))} /></label>}<GlassButton size="sm" onClick={() => { setFilter(draftFilter); setPage(0) }}>{DB.applyFilter}</GlassButton><GlassButton size="sm" onClick={() => { setFilter(null); setFilterOpen(false) }}>{DB.clearFilter}</GlassButton></div>}{data.values.length ? <div className="db-grid-wrap"><table className="db-table db-table--grid"><thead><tr>{columns.map((column) => <th key={column}><button type="button" onClick={() => { const direction = sort?.column === column && sort.direction === 'ASC' ? 'DESC' : 'ASC'; setSort({ column, direction }); setPage(0) }} aria-label={`${column}, ${sort?.column === column && sort.direction === 'ASC' ? DB.sortDescending : DB.sortAscending}`}>{column}<span aria-hidden>{sort?.column === column ? (sort.direction === 'ASC' ? ' ↑' : ' ↓') : ''}</span></button></th>)}</tr></thead><tbody>{data.values.map((row, index) => <tr key={index} tabIndex={0} onClick={() => onRow(row)} onKeyDown={(e) => e.key === 'Enter' && onRow(row)}>{row.map((value, cell) => <td key={cell} className={columns[cell].endsWith('_at') || columns[cell] === 'id' ? 'db-mono' : ''}>{mask(columns[cell], value, showSensitive)}</td>)}</tr>)}</tbody></table></div> : <EmptyBrowse />}{total > pageSize && <div className="db-pager"><GlassButton size="sm" disabled={page <= 0} onClick={() => setPage((p) => p - 1)}>{DB.previous}</GlassButton><span>{DB.page} {page + 1} {DB.of} {pages}</span><GlassButton size="sm" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>{DB.next}</GlassButton></div>}</section></div>
}

function EmptyBrowse() { return <div className="db-empty"><h3>{DB.noRows}</h3><p>{DB.noRowsDetail}</p></div> }

function readTable(db: Database, table: string, pageSize: number, page: number, sort: { column: string; direction: 'ASC' | 'DESC' } | null, filter: Filter | null, hardLimit = pageSize) {
  const names = db.exec("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts_%' AND name NOT LIKE 'items_fts'")[0]?.values.map((row) => String(row[0])) ?? []
  const pragma = db.exec(`PRAGMA table_info(${q(table)})`)[0]?.values ?? []
  const columns = pragma.map((row) => String(row[1]))
  const where = filter?.column && columns.includes(filter.column) ? filter.operator === 'is null' ? ` WHERE ${q(filter.column)} IS NULL` : ` WHERE ${q(filter.column)} ${filter.operator === 'contains' ? 'LIKE' : filter.operator} ?` : ''
  const params = filter?.operator === 'contains' ? [`%${filter.value}%`] : filter && filter.operator !== 'is null' ? [valueForSql(filter.value)] : []
  const order = sort && columns.includes(sort.column) ? ` ORDER BY ${q(sort.column)} ${sort.direction}` : ''
  const count = db.exec(`SELECT count(*) FROM ${q(table)}${where}`, params)[0]?.values[0]?.[0] ?? 0
  const result = db.exec(`SELECT ${columns.map(q).join(', ')} FROM ${q(table)}${where}${order} LIMIT ${Math.min(hardLimit, ROW_LIMIT)} OFFSET ${page * pageSize}`, params)[0]
  return { columns, values: result?.values ?? [], total: Number(count), tables: names }
}

function SqlView({ db, writeMode, onRequestWrite, onStatus, showSensitive }: { db: Database; writeMode: boolean; onRequestWrite: () => void; onStatus: (value: string) => void; showSensitive: boolean }) {
  const [sql, setSql] = useState<string>(DB.starterQuery)
  const [result, setResult] = useState<QueryResult | null>(null)
  const [error, setError] = useState<SqlError | null>(null)
  const [running, setRunning] = useState(false)
  const [selection, setSelection] = useState<{ start: number; end: number } | null>(null)
  const [backupDone, setBackupDone] = useState(false)
  const editor = useRef<HTMLTextAreaElement>(null)
  const lines = sql.split('\n').length
  const runSql = async (selected: boolean) => {
    const source = selected && selection ? sql.slice(selection.start, selection.end) : sql
    const guard = guardStatement(source, writeMode)
    setError(guard)
    setResult(null)
    if (guard) { onStatus(DB.statusFailure); return }
    const write = isWrite(source)
    setRunning(true)
    onStatus(DB.statusRunning)
    const started = performance.now()
    try {
      if (write && !backupDone) { await actions.backupNow('before_write'); setBackupDone(true) }
      const parts = statementParts(source)
      let last: QueryResult = { columns: [], values: [] }
      for (const statement of parts) {
        const before = db.getRowsModified()
        const output = db.exec(statement)
        const resultSet = output[0]
        if (resultSet) {
          const values = resultSet.values.slice(0, ROW_LIMIT)
          last = { columns: resultSet.columns, values, truncated: resultSet.values.length > ROW_LIMIT }
        } else last = { columns: [], values: [], affected: db.getRowsModified() - before }
        if (write) actions.auditStatement(await digest(statement), db.getRowsModified() - before)
      }
      setResult(last)
      setError(null)
      const elapsed = ((performance.now() - started) / 1000).toFixed(3)
      onStatus(`${DB.statusSuccess} ${elapsed}s`)
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : String(caught)
      setError({ title: DB.errorTitle, detail: plainSqlError(message), hint: DB.errorHint })
      onStatus(DB.statusFailure)
    } finally { setRunning(false) }
  }
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); void runSql(false) } }
  return <div className="db-sql-view"><div className="db-section-head"><div><p className="db-kicker">{DB.sql}</p><h2>{DB.sqlTitle}</h2><p>{DB.sqlLead}</p></div><div className="db-mode"><Chip tone={writeMode ? 'warn' : 'good'} dot>{writeMode ? DB.writeMode : DB.readOnly}</Chip><Switch checked={writeMode} onChange={(checked) => checked && onRequestWrite()} label={DB.writeModeLabel} description={DB.writeModeDescription} size="sm" /></div></div>{writeMode && <Notice tone="warn">{DB.writeBanner}</Notice>}<div className="db-phone-only"><Notice tone="info">{DB.phoneSqlNotice}</Notice></div><div className="db-editor"><div className="db-line-numbers" aria-hidden>{Array.from({ length: lines }, (_, i) => <span key={i}>{i + 1}</span>)}</div><textarea ref={editor} aria-label={DB.editorLabel} value={sql} onChange={(event) => setSql(event.target.value)} onKeyDown={onKeyDown} onSelect={(event) => { const target = event.currentTarget; setSelection({ start: target.selectionStart, end: target.selectionEnd }) }} spellCheck={false} /></div><div className="db-sql-actions"><GlassActionButton size="md" onAction={() => runSql(false)} pendingLabel={DB.runPending} successLabel={DB.runSuccess} errorLabel={DB.runError} resetKey={sql} disabled={running}>{DB.run}</GlassActionButton><GlassButton size="md" disabled={!selection || selection.start === selection.end} onClick={() => void runSql(true)}>{DB.runSelection}</GlassButton><GlassButton size="md" onClick={() => setSql(formatSql(sql))}>{DB.format}</GlassButton><span className="db-keyboard-hint">{DB.keyboardHint}</span></div>{error && <Notice tone="crit" title={error.title}>{error.detail}<p className="db-error-hint">{error.hint}</p></Notice>}<div className="db-result-head"><h3>{DB.resultTitle}</h3>{result && <span className="count">{result.affected === undefined ? `${result.values.length} ${result.values.length === 1 ? DB.rowReturned : DB.rowsReturned}` : `${result.affected} ${result.affected === 1 ? DB.rowAffected : DB.rowsAffected}`}</span>}</div>{result ? <ResultGrid result={result} showSensitive={showSensitive} /> : <div className="db-empty"><p>{DB.noResult}</p></div>}{result?.truncated && <Notice tone="warn">{DB.truncated}</Notice>}</div>
}

function ResultGrid({ result, showSensitive }: { result: QueryResult; showSensitive: boolean }) { return <div className="db-grid-wrap"><table className="db-table db-table--grid"><thead><tr>{result.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{result.values.map((row, index) => <tr key={index}>{row.map((value, cell) => <td key={cell} className="db-mono">{mask(result.columns[cell], value, showSensitive)}</td>)}</tr>)}</tbody></table></div> }

function BackupsView({ state, backingUp, backupResetKey, lastBackup, error, onBackup, db, showSensitive }: { state: State; backingUp: boolean; backupResetKey: number; lastBackup: Backup | null; error: boolean; onBackup: () => void; db: Database; showSensitive: boolean }) {
  const download = () => { try { downloadBlob(new Uint8Array(db.export()), 'library.sqlite3', 'application/vnd.sqlite3') } catch { /* the view remains usable */ } }
  return <div className="db-backups"><div className="db-section-head"><div><p className="db-kicker">{DB.backups}</p><h2>{DB.backupsTitle}</h2><p>{DB.backupsLead}</p></div><div className="db-actions"><GlassActionButton onAction={onBackup} pendingLabel={DB.backupPending} successLabel={DB.backupSuccess} resetKey={backupResetKey}>{DB.backUpNow}</GlassActionButton><GlassButton size="md" onClick={download}>{DB.download}</GlassButton></div></div>{error && <Notice tone="crit">{DB.backupFailed}</Notice>}{lastBackup && <Notice tone="good">{DB.statusBackup} {lastBackup.name}</Notice>}<div className="db-backup-list">{state.backups.length ? state.backups.map((backup) => <div className="db-backup-row" key={`${backup.name}-${backup.at}`}><div><strong className="db-mono">{backup.name}</strong><p>{formatDate(backup.at)} · {backup.trigger === 'before_write' ? DB.backupTriggerBeforeWrite : DB.backupTriggerManual}</p></div><span className="db-mono">{formatSize(backup.size)}</span></div>) : <div className="db-empty"><h3>{DB.noBackups}</h3><p>{DB.noBackupsDetail}</p></div>}</div><Notice tone="info">{DB.restoreNote}</Notice></div>
}

function WriteDialog({ onClose, onConfirm }: { onClose: () => void; onConfirm: () => void }) { return <GlassDialog open onOpenChange={(open) => !open && onClose()}><GlassDialogContent><GlassDialogTitle>{DB.writeConfirmTitle}</GlassDialogTitle><GlassDialogDescription>{DB.writeConfirmDescription}</GlassDialogDescription><GlassSlideToConfirm onConfirm={async () => { onConfirm() }} pendingLabel={DB.writeConfirmPending} successLabel={DB.writeConfirmSuccess} resetAfter={600} shimmer={false}>{DB.writeConfirmInstruction}</GlassSlideToConfirm><GlassDialogFooter><GlassDialogClose onClick={onClose}>{DB.cancel}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog> }

function RowDialog({ row, showSensitive, onClose }: { row: unknown[]; showSensitive: boolean; onClose: () => void }) { return <GlassDialog open onOpenChange={(open) => !open && onClose()}><GlassDialogContent><GlassDialogTitle>{DB.rowDetails}</GlassDialogTitle><GlassDialogDescription>{DB.sensitiveDescription}</GlassDialogDescription><div className="db-row-details">{row.map((value, index) => <div key={index}><span className="db-mono">{index + 1}</span><span className="db-mono">{mask(String(index + 1), value, showSensitive)}</span></div>)}</div><GlassDialogFooter><GlassDialogClose onClick={onClose}>{DB.close}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog> }

function plainSqlError(message: string) { return message.replace(/\s+at\s+.*$/i, '').replace(/^Error:\s*/i, '') }
async function digest(sql: string) { const bytes = new TextEncoder().encode(sql); const hash = await crypto.subtle.digest('SHA-256', bytes); return Array.from(new Uint8Array(hash).slice(0, 4), (byte) => byte.toString(16).padStart(2, '0')).join('') }
function csvCell(value: string) { const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value; return `"${safe.replaceAll('"', '""')}"` }
function downloadBlob(data: BlobPart, name: string, type: string) { const blob = new Blob([data], { type }); const url = URL.createObjectURL(blob); const anchor = document.createElement('a'); anchor.href = url; anchor.download = name; anchor.click(); window.setTimeout(() => URL.revokeObjectURL(url), 500) }
function formatSql(sql: string) { return sql.replace(/\s+/g, ' ').replace(/\s*;\s*$/, ';').trim() }
