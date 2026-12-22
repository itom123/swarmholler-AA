import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { GlassActionButton, GlassButton, GlassSlideToConfirm, GlassTabs } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import Switch from '@/components/liquid-glass/controls/Switch'
import { formatDate, formatSize } from '@/proto/store'
import { DB } from '@/copy/studio'
import { StudioApiError, createStudioApi, type Backup, type QueryResponse, type RowFilterOperator, type RowsResponse, type SchemaObject, type SchemaResponse } from '@/library/studio-api'
import { Panel, Notice, Chip } from '@/ui/kit'
import './studio.css'

const studioApi = createStudioApi()
const SENSITIVE = new Set(['email_outbox.vars_json'])
const ROW_LIMIT = 500

type StudioTab = 'structure' | 'browse' | 'sql' | 'backups'
type FilterOperator = '=' | '!=' | '<' | '>' | 'contains' | 'is null'
type Filter = { column: string; operator: FilterOperator; value: string }
type SqlError = { title: string; detail: string; hint: string }
type QueryResult = {
  mode: 'read' | 'write'
  columns: string[]
  values: unknown[][]
  rowCount: number
  truncated: boolean
  elapsedMs: number
  changes?: number
  backup?: Backup | null
}
type RowDrawer = { columns: string[]; row: unknown[] }

const textValue = (value: unknown) => value === null || value === undefined ? 'NULL' : typeof value === 'object' ? JSON.stringify(value) : String(value)
const isSensitive = (column: string) => {
  const name = column.toLowerCase()
  return SENSITIVE.has(name) || name.endsWith('_hash') || name.endsWith('_token') || name.endsWith('token_hash') || name.endsWith('secret')
}
const mask = (column: string, value: unknown, show: boolean) => isSensitive(column) && !show && value !== null && value !== undefined ? DB.maskedValue : textValue(value)

function timestampMs(value: string | number) {
  const number = typeof value === 'number' ? value : Date.parse(value)
  if (!Number.isFinite(number)) return null
  return number < 10_000_000_000 ? number * 1000 : number
}

function dateLabel(value: string | number) {
  const ms = timestampMs(value)
  return ms === null ? String(value) : formatDate(ms)
}

function rowCountLabel(rows: number | null | undefined) {
  if (rows === null || rows === undefined) return DB.rowsUnknown
  return `${rows} ${rows === 1 ? DB.row : DB.rows}`
}

/** The old local guard remains advisory only. The server is authoritative for every statement. */
function statementParts(sql: string) {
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
    if (quote) {
      if (c === quote && sql[i - 1] !== '\\') {
        if ((quote === "'" || quote === '"') && n === quote) i += 1
        else quote = null
      }
      continue
    }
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
  const statement = statements[0]
  if (/\b(?:ATTACH|DETACH)\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenAttach, hint: DB.forbiddenHint }
  if (/\bload_extension\s*\(/i.test(statement) || /\bload_extension\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenLoadExtension, hint: DB.forbiddenHint }
  if (/\bVACUUM\s+INTO\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.forbiddenVacuumInto, hint: DB.forbiddenHint }
  if (!writeMode && !/^(?:SELECT|EXPLAIN|WITH|PRAGMA)\b/i.test(statement)) return { title: DB.forbiddenTitle, detail: DB.readOnlyRefusal, hint: DB.forbiddenHint }
  return null
}

function sessionExpired(error: unknown) {
  return error instanceof StudioApiError && error.status === 401
}

function loadErrorCopy(error: unknown) {
  if (sessionExpired(error)) return { title: DB.sessionExpiredTitle, detail: DB.sessionExpired }
  return { title: DB.loadError, detail: DB.loadErrorDetail }
}

function queryErrorCopy(error: unknown): SqlError {
  if (sessionExpired(error)) return { title: DB.sessionExpiredTitle, detail: DB.sessionExpired, hint: DB.errorHint }
  if (!(error instanceof StudioApiError)) {
    return { title: DB.errorTitle, detail: error instanceof Error ? error.message : String(error), hint: DB.errorHint }
  }
  switch (error.code) {
    case 'studio_read_only':
      return { title: DB.forbiddenTitle, detail: DB.readOnlyRefusal, hint: DB.forbiddenHint }
    case 'studio_forbidden_statement':
      return { title: DB.forbiddenTitle, detail: error.message, hint: DB.forbiddenHint }
    case 'studio_sql_error':
      return { title: DB.errorTitle, detail: error.message, hint: DB.errorHint }
    case 'studio_timeout':
      return { title: DB.timeoutTitle, detail: DB.timeoutDetail, hint: DB.errorHint }
    case 'studio_write_unconfirmed':
      return { title: DB.forbiddenTitle, detail: DB.writeUnconfirmed, hint: DB.forbiddenHint }
    default:
      return { title: DB.errorTitle, detail: error.message, hint: DB.errorHint }
  }
}

export function DatabaseStudio() {
  const [tab, setTab] = useState<StudioTab>('structure')
  const [schema, setSchema] = useState<SchemaResponse | null>(null)
  const [loadError, setLoadError] = useState<unknown | null>(null)
  const [selectedTable, setSelectedTable] = useState('items')
  const [selectedObject, setSelectedObject] = useState<SchemaObject | null>(null)
  const [showSensitive, setShowSensitive] = useState(false)
  const [rowDrawer, setRowDrawer] = useState<RowDrawer | null>(null)
  const [writeMode, setWriteMode] = useState(false)
  const [confirmWrite, setConfirmWrite] = useState(false)
  const [copied, setCopied] = useState(false)
  const [status, setStatus] = useState<string>(DB.statusLoading)

  const loadSchema = useCallback(async () => {
    setSchema(null)
    setLoadError(null)
    setStatus(DB.statusLoading)
    try {
      const next = await studioApi.schema()
      setSchema(next)
      setStatus(DB.statusReady)
    } catch (error) {
      setLoadError(error)
      setStatus(DB.statusFailure)
    }
  }, [])

  useEffect(() => { void loadSchema() }, [loadSchema])
  useEffect(() => () => { setShowSensitive(false); setWriteMode(false) }, [])
  useEffect(() => {
    if (!schema) return
    const browsable = schema.objects.filter((object) => object.type === 'table' || object.type === 'view')
    if (!browsable.some((object) => object.name === selectedTable)) setSelectedTable(browsable[0]?.name ?? '')
  }, [schema, selectedTable])

  if (loadError) {
    const copy = loadErrorCopy(loadError)
    return <StudioFrame><Notice tone="crit" title={copy.title}>{copy.detail}<div className="db-actions"><GlassButton onClick={() => void loadSchema()}>{DB.retry}</GlassButton></div></Notice></StudioFrame>
  }
  if (!schema) return <StudioFrame><div className="db-loading" role="status" aria-live="polite"><span className="db-spinner" aria-hidden /><h2>{DB.loading}</h2><p>{DB.loadingDetail}</p></div></StudioFrame>

  return <StudioFrame>
    <div className="db-toolbar">
      <GlassTabs aria-label={DB.tabsLabel} value={tab} onValueChange={setTab} size="md" options={[{ value: 'structure', label: DB.structure }, { value: 'browse', label: DB.browse }, { value: 'sql', label: DB.sql }, { value: 'backups', label: DB.backups }]} />
      <span className="db-scope">{DB.allDatabaseOnly}</span>
    </div>
    {tab === 'structure' && <StructureView schema={schema} selectedTable={selectedTable} selectedObject={selectedObject} onSelectTable={(name) => { setSelectedTable(name); setSelectedObject(null) }} onSelectObject={setSelectedObject} copied={copied} onCopy={async (sql) => { await navigator.clipboard?.writeText(sql); setCopied(true); setStatus(DB.statusCopied); window.setTimeout(() => setCopied(false), 1400) }} />}
    {tab === 'browse' && <BrowseView schema={schema} table={selectedTable} showSensitive={showSensitive} setShowSensitive={setShowSensitive} onTable={(name) => { setSelectedTable(name); setRowDrawer(null) }} onRow={setRowDrawer} />}
    {tab === 'sql' && <SqlView writeMode={writeMode} onRequestWrite={() => setConfirmWrite(true)} onStatus={setStatus} showSensitive={showSensitive} />}
    {tab === 'backups' && <BackupsView />}
    {confirmWrite && <WriteDialog onClose={() => setConfirmWrite(false)} onConfirm={() => { setWriteMode(true); setConfirmWrite(false); setStatus(DB.statusReady) }} />}
    {rowDrawer && <RowDialog columns={rowDrawer.columns} row={rowDrawer.row} showSensitive={showSensitive} onClose={() => setRowDrawer(null)} />}
    <p className="db-live" aria-live="polite">{status}</p>
  </StudioFrame>
}

function StudioFrame({ children }: { children: ReactNode }) {
  return <section className="db-studio" aria-labelledby="db-studio-title">{children}</section>
}

function ObjectList({ schema, selectedTable, selectedObject, onSelectTable, onSelectObject }: { schema: SchemaResponse; selectedTable: string; selectedObject: SchemaObject | null; onSelectTable: (name: string) => void; onSelectObject: (object: SchemaObject) => void }) {
  const tables = schema.objects.filter((object) => object.type === 'table' && !object.virtual && !object.name.startsWith('items_fts'))
  const search = schema.objects.filter((object) => object.virtual || object.name.startsWith('items_fts'))
  const other = schema.objects.filter((object) => !tables.includes(object) && !search.includes(object))
  return <aside className="db-sidebar" aria-label={DB.schemaLabel}>
    <p className="db-side-label">{DB.tablesGroup}</p>
    <div className="db-object-list">{tables.map((object) => <ObjectButton key={object.name} object={object} selected={selectedTable === object.name && !selectedObject} onClick={() => onSelectTable(object.name)} />)}</div>
    <p className="db-side-label">{DB.viewsGroup} · {DB.indexesGroup} · {DB.triggersGroup}</p>
    <div className="db-object-list">{other.slice(0, 18).map((object) => <ObjectButton key={`${object.type}-${object.name}`} object={object} selected={selectedObject?.name === object.name} onClick={() => onSelectObject(object)} />)}</div>
    {search.length > 0 && <><p className="db-side-label">{DB.searchGroup}</p><div className="db-object-list">{search.map((object) => <ObjectButton key={`${object.type}-${object.name}`} object={object} selected={selectedObject?.name === object.name} onClick={() => onSelectObject(object)} />)}</div></>}
  </aside>
}

function ObjectButton({ object, selected, onClick }: { object: SchemaObject; selected: boolean; onClick: () => void }) {
  return <button type="button" className="db-object" data-selected={selected} onClick={onClick} title={object.name}><span><strong>{object.name}</strong><small>{object.type === 'table' || object.type === 'view' ? rowCountLabel(object.rows) : object.type}</small></span><span className="db-object-mark" aria-hidden>›</span></button>
}

function StructureView({ schema, selectedTable, selectedObject, onSelectTable, onSelectObject, copied, onCopy }: { schema: SchemaResponse; selectedTable: string; selectedObject: SchemaObject | null; onSelectTable: (name: string) => void; onSelectObject: (object: SchemaObject) => void; copied: boolean; onCopy: (sql: string) => void }) {
  const selected = selectedObject ?? schema.objects.find((object) => object.name === selectedTable && (object.type === 'table' || object.type === 'view')) ?? null
  const columns = selected?.columns ?? []
  const foreignKeys = selected?.foreign_keys ?? []
  const indexes = selected?.indexes ?? []
  return <div className="db-workspace"><ObjectList schema={schema} selectedTable={selectedTable} selectedObject={selectedObject} onSelectTable={onSelectTable} onSelectObject={onSelectObject} /><section className="db-main">
    <div className="db-section-head"><div><p className="db-kicker">{selected?.type ?? DB.structure}</p><h2>{selected?.name ?? DB.structureTitle}</h2><p>{selected ? rowCountLabel(selected.rows) : DB.noCreateSql}</p>{schema.file && <p className="db-scope">{DB.fileSize}: {formatSize(schema.file.size_bytes)} · {DB.journalMode}: {schema.file.journal_mode}</p>}</div></div>
    {selected?.virtual && <Notice tone="info">{DB.ftsNote}</Notice>}
    <Panel title={DB.columns}><div className="db-table-scroll"><table className="db-table"><thead><tr><th>{DB.columnName}</th><th>{DB.columnType}</th><th>{DB.notNull}</th><th>{DB.defaultValue}</th><th>{DB.primaryKey}</th></tr></thead><tbody>{columns.length ? columns.map((column) => <tr key={`${column.cid}-${column.name}`}><td className="db-mono">{column.name}</td><td className="db-mono">{column.type || DB.none}</td><td className="db-mono">{Number(column.notnull) ? DB.yes : DB.no}</td><td className="db-mono">{column.default === null || column.default === undefined ? DB.none : textValue(column.default)}</td><td className="db-mono">{Number(column.pk) ? DB.yes : DB.no}</td></tr>) : <tr><td colSpan={5}>{DB.noCreateSql}</td></tr>}</tbody></table></div></Panel>
    <div className="db-two-col"><Panel title={DB.foreignKeys}><div className="db-table-scroll"><table className="db-table"><thead><tr><th>{DB.columnName}</th><th>{DB.foreignKeyTable}</th><th>{DB.foreignKeyUpdate}</th><th>{DB.foreignKeyDelete}</th></tr></thead><tbody>{foreignKeys.length ? foreignKeys.map((key) => <tr key={`${key.from}-${key.table}-${key.to}`}><td className="db-mono">{key.from}</td><td className="db-mono">{key.to} · {key.table}</td><td className="db-mono">{key.on_update}</td><td className="db-mono">{key.on_delete}</td></tr>) : <tr><td colSpan={4}>{DB.noForeignKeys}</td></tr>}</tbody></table></div></Panel><Panel title={DB.indexes}><div className="db-index-list">{indexes.length ? indexes.map((index) => <p key={index.name}><span className="db-mono">{index.name} · {index.columns.join(', ')}</span><Chip>{Number(index.unique) ? 'unique' : 'index'}</Chip></p>) : <p>{DB.noIndexes}</p>}</div></Panel></div>
    <Panel title={DB.createSql} actions={selected?.sql ? <GlassButton size="sm" onClick={() => onCopy(selected.sql!)}>{copied ? DB.copiedSql : DB.copySql}</GlassButton> : null}><pre className="db-sql-plain" tabIndex={0}>{selected?.sql ?? DB.noCreateSql}</pre></Panel>
  </section></div>
}

function BrowseView({ schema, table, showSensitive, setShowSensitive, onTable, onRow }: { schema: SchemaResponse; table: string; showSensitive: boolean; setShowSensitive: (value: boolean) => void; onTable: (table: string) => void; onRow: (row: RowDrawer) => void }) {
  const [pageSize, setPageSize] = useState(50)
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState<{ column: string; direction: 'asc' | 'desc' } | null>(null)
  const [filterOpen, setFilterOpen] = useState(false)
  const [filter, setFilter] = useState<Filter | null>(null)
  const [draftFilter, setDraftFilter] = useState<Filter>({ column: '', operator: '=', value: '' })
  const [data, setData] = useState<RowsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<unknown | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<unknown | null>(null)
  const tableOptions = useMemo(() => schema.objects.filter((object) => object.type === 'table' || object.type === 'view').map((object) => ({ value: object.name, label: object.name })), [schema])
  const schemaColumns = schema.objects.find((object) => object.name === table)?.columns?.map((column) => column.name) ?? []
  const columns = data?.columns ?? schemaColumns
  const total = data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const apiFilter = useMemo(() => filter ? { column: filter.column, operator: filterOperator(filter.operator), value: filter.value } : null, [filter])

  const loadRows = useCallback(async () => {
    if (!table) return
    setLoading(true)
    setError(null)
    try {
      const result = await studioApi.rows(table, { page, pageSize, sort: sort?.column, direction: sort?.direction, filter: apiFilter, reveal: showSensitive })
      setData(result)
    } catch (caught) {
      setError(caught)
    } finally {
      setLoading(false)
    }
  }, [apiFilter, page, pageSize, showSensitive, sort, table])

  useEffect(() => { setPage(1); setSort(null); setFilter(null); setData(null); setDraftFilter({ column: schemaColumns[0] ?? '', operator: '=', value: '' }) }, [table]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void loadRows() }, [loadRows])

  const exportRows = async (format: 'csv' | 'json') => {
    setExporting(true)
    setExportError(null)
    try {
      const file = await studioApi.export({ format, table, reveal: showSensitive })
      downloadFile(file.blob, file.filename)
      setMenuOpen(false)
    } catch (caught) {
      setExportError(caught)
    } finally {
      setExporting(false)
    }
  }

  const errorPanel = error ? <Notice tone="crit" title={sessionExpired(error) ? DB.sessionExpiredTitle : DB.loadError}>{sessionExpired(error) ? DB.sessionExpired : DB.loadErrorDetail}<div className="db-actions"><GlassButton size="sm" onClick={() => void loadRows()}>{DB.retry}</GlassButton></div></Notice> : null
  return <div className="db-workspace db-workspace--browse"><aside className="db-sidebar db-sidebar--browse"><GlassSelect label={DB.tableLabel} value={table} onValueChange={(value) => value && onTable(value)} options={tableOptions} className="w-full" /><Switch checked={showSensitive} onChange={setShowSensitive} label={DB.sensitiveLabel} description={DB.sensitiveDescription} size="sm" /></aside><section className="db-main">
    <div className="db-section-head"><div><p className="db-kicker">{DB.browse}</p><h2>{table}</h2><p>{total} {total === 1 ? DB.row : DB.rows}</p></div><div className="db-actions"><GlassButton size="sm" onClick={() => void loadRows()} disabled={loading}>{DB.refresh}</GlassButton><div className="db-export"><GlassButton size="sm" onClick={() => setMenuOpen((open) => !open)} aria-expanded={menuOpen} disabled={exporting}>{DB.export}</GlassButton>{menuOpen && <div className="db-popover" role="menu"><button type="button" onClick={() => void exportRows('csv')}>{DB.exportCsv}</button><button type="button" onClick={() => void exportRows('json')}>{DB.exportJson}</button></div>}</div></div></div>
    <p className="db-lead">{DB.browseLead}</p><div className="db-browse-controls"><GlassButton size="sm" onClick={() => setFilterOpen((open) => !open)}>{DB.addFilter}</GlassButton><GlassSelect label={DB.pageSizeLabel} value={String(pageSize)} onValueChange={(value) => { if (value) { setPageSize(Number(value)); setPage(1) } }} options={['25', '50', '100', '200'].map((value) => ({ value, label: value }))} className="db-page-select" /></div>
    {filterOpen && <div className="db-filter"><GlassSelect label={DB.filterColumn} value={draftFilter.column} onValueChange={(value) => value && setDraftFilter((current) => ({ ...current, column: value }))} options={columns.map((column) => ({ value: column, label: column }))} /><GlassSelect label={DB.filterOperator} value={draftFilter.operator} onValueChange={(value) => value && setDraftFilter((current) => ({ ...current, operator: value as FilterOperator }))} options={['=', '!=', '<', '>', 'contains', 'is null'].map((value) => ({ value, label: value }))} />{draftFilter.operator !== 'is null' && <label className="db-filter-input">{DB.filterValue}<input value={draftFilter.value} placeholder={DB.filterValuePlaceholder} onChange={(event) => setDraftFilter((current) => ({ ...current, value: event.target.value }))} /></label>}<GlassButton size="sm" onClick={() => { setFilter(draftFilter); setPage(1) }}>{DB.applyFilter}</GlassButton><GlassButton size="sm" onClick={() => { setFilter(null); setPage(1); setFilterOpen(false) }}>{DB.clearFilter}</GlassButton></div>}
    {exportError !== null && <Notice tone="crit">{sessionExpired(exportError) ? DB.sessionExpired : DB.loadErrorDetail}</Notice>}
    {errorPanel}{loading && !data ? <div className="db-loading" role="status"><span className="db-spinner" aria-hidden /><p>{DB.loading}</p></div> : data?.rows.length ? <div className="db-grid-wrap"><table className="db-table db-table--grid"><thead><tr>{columns.map((column) => <th key={column}><button type="button" onClick={() => { const direction = sort?.column === column && sort.direction === 'asc' ? 'desc' : 'asc'; setSort({ column, direction }); setPage(1) }} aria-label={`${column}, ${sort?.column === column && sort.direction === 'asc' ? DB.sortDescending : DB.sortAscending}`}>{column}<span aria-hidden>{sort?.column === column ? (sort.direction === 'asc' ? ' ↑' : ' ↓') : ''}</span></button></th>)}</tr></thead><tbody>{data.rows.map((row, index) => <tr key={index} tabIndex={0} onClick={() => onRow({ columns, row })} onKeyDown={(event) => event.key === 'Enter' && onRow({ columns, row })}>{row.map((value, cell) => <td key={cell} className={columns[cell]?.endsWith('_at') || columns[cell] === 'id' ? 'db-mono' : ''}>{mask(columns[cell] ?? String(cell + 1), value, showSensitive)}</td>)}</tr>)}</tbody></table></div> : !error && <EmptyBrowse />}
    {(data && (data.has_next || page > 1)) && <div className="db-pager"><GlassButton size="sm" disabled={page <= 1 || loading} onClick={() => setPage((current) => current - 1)}>{DB.previous}</GlassButton><span>{DB.page} {page} {DB.of} {pages}</span><GlassButton size="sm" disabled={!data.has_next || loading} onClick={() => setPage((current) => current + 1)}>{DB.next}</GlassButton></div>}
  </section></div>
}

function filterOperator(operator: FilterOperator): RowFilterOperator {
  if (operator === '=') return 'eq'
  if (operator === '!=') return 'ne'
  if (operator === '<') return 'lt'
  if (operator === '>') return 'gt'
  if (operator === 'is null') return 'is_null'
  return 'contains'
}

function EmptyBrowse() { return <div className="db-empty"><h3>{DB.noRows}</h3><p>{DB.noRowsDetail}</p></div> }

function SqlView({ writeMode, onRequestWrite, onStatus, showSensitive }: { writeMode: boolean; onRequestWrite: () => void; onStatus: (value: string) => void; showSensitive: boolean }) {
  const [sql, setSql] = useState<string>(DB.starterQuery)
  const [result, setResult] = useState<QueryResult | null>(null)
  const [error, setError] = useState<SqlError | null>(null)
  const [running, setRunning] = useState(false)
  const [selection, setSelection] = useState<{ start: number; end: number } | null>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const lines = sql.split('\n').length

  const runSql = async (selected: boolean) => {
    const source = selected && selection ? sql.slice(selection.start, selection.end) : sql
    const hint = guardStatement(source, writeMode)
    if (hint?.detail === DB.statusIdle) {
      setError(hint)
      onStatus(DB.statusFailure)
      return
    }
    // Deliberately do not reject other client hints. The server enforces the contract and returns the authoritative reason.
    setError(null)
    setResult(null)
    setRunning(true)
    onStatus(DB.statusRunning)
    try {
      const response = await studioApi.query({ sql: source, mode: writeMode ? 'write' : 'read', confirm_write: writeMode, max_rows: ROW_LIMIT, reveal: showSensitive })
      setResult(queryResultFrom(response))
      onStatus(`${DB.statusSuccess} ${response.elapsed_ms}ms`)
    } catch (caught) {
      setError(queryErrorCopy(caught))
      onStatus(DB.statusFailure)
    } finally {
      setRunning(false)
    }
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); void runSql(false) } }
  return <div className="db-sql-view"><div className="db-section-head"><div><p className="db-kicker">{DB.sql}</p><h2>{DB.sqlTitle}</h2><p>{DB.sqlLead}</p></div><div className="db-mode"><Chip tone={writeMode ? 'warn' : 'good'} dot>{writeMode ? DB.writeMode : DB.readOnly}</Chip><Switch checked={writeMode} onChange={(checked) => checked ? onRequestWrite() : undefined} label={DB.writeModeLabel} description={DB.writeModeDescription} size="sm" /></div></div>{writeMode && <Notice tone="warn">{DB.writeBanner}</Notice>}<div className="db-phone-only"><Notice tone="info">{DB.phoneSqlNotice}</Notice></div><div className="db-editor"><div className="db-line-numbers" aria-hidden>{Array.from({ length: lines }, (_, index) => <span key={index}>{index + 1}</span>)}</div><textarea ref={editor} aria-label={DB.editorLabel} value={sql} onChange={(event) => setSql(event.target.value)} onKeyDown={onKeyDown} onSelect={(event) => { const target = event.currentTarget; setSelection({ start: target.selectionStart, end: target.selectionEnd }) }} spellCheck={false} /></div><div className="db-sql-actions"><GlassActionButton size="md" onAction={() => runSql(false)} pendingLabel={DB.runPending} successLabel={DB.runSuccess} errorLabel={DB.runError} resetKey={sql} disabled={running}>{DB.run}</GlassActionButton><GlassButton size="md" disabled={!selection || selection.start === selection.end} onClick={() => void runSql(true)}>{DB.runSelection}</GlassButton><GlassButton size="md" onClick={() => setSql(formatSql(sql))}>{DB.format}</GlassButton><span className="db-keyboard-hint">{DB.keyboardHint}</span></div>{error && <Notice tone="crit" title={error.title}>{error.detail}<p className="db-error-hint">{error.hint}</p></Notice>}
    <div className="db-result-head"><h3>{DB.resultTitle}</h3>{result && <span className="count">{result.mode === 'write' ? `${result.changes ?? 0} ${(result.changes ?? 0) === 1 ? DB.rowAffected : DB.rowsAffected}` : `${result.rowCount} ${result.rowCount === 1 ? DB.rowReturned : DB.rowsReturned}`} · {DB.elapsed} {result.elapsedMs}ms</span>}</div>
    {result?.backup && <Notice tone="good">{DB.backupMade} {result.backup.name}</Notice>}
    {result ? <ResultGrid result={result} showSensitive={showSensitive} /> : <div className="db-empty"><p>{DB.noResult}</p></div>}{result?.truncated && <Notice tone="warn">{DB.truncated}</Notice>}
  </div>
}

function queryResultFrom(response: QueryResponse): QueryResult {
  return { mode: response.mode, columns: response.columns ?? [], values: response.rows ?? [], rowCount: response.row_count ?? response.changes ?? 0, truncated: response.truncated === true, elapsedMs: response.elapsed_ms, changes: response.changes, backup: response.backup ?? null }
}

function ResultGrid({ result, showSensitive }: { result: QueryResult; showSensitive: boolean }) {
  if (!result.columns.length) return <div className="db-empty"><p>{result.mode === 'write' ? `${result.changes ?? 0} ${result.changes === 1 ? DB.rowAffected : DB.rowsAffected}` : DB.noResult}</p></div>
  return <div className="db-grid-wrap"><table className="db-table db-table--grid"><thead><tr>{result.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{result.values.map((row, index) => <tr key={index}>{row.map((value, cell) => <td key={cell} className="db-mono">{mask(result.columns[cell] ?? String(cell + 1), value, showSensitive)}</td>)}</tr>)}</tbody></table></div>
}

function BackupsView() {
  const [backups, setBackups] = useState<Backup[]>([])
  const [loading, setLoading] = useState(true)
  const [backingUp, setBackingUp] = useState(false)
  const [error, setError] = useState<unknown | null>(null)
  const [backupResetKey, setBackupResetKey] = useState(0)
  const [lastBackup, setLastBackup] = useState<Backup | null>(null)

  const loadBackups = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setBackups(await studioApi.backups())
    } catch (caught) {
      setError(caught)
    } finally {
      setLoading(false)
    }
  }, [])
  useEffect(() => { void loadBackups() }, [loadBackups])

  const handleBackup = async () => {
    if (backingUp) return
    setBackingUp(true)
    setError(null)
    try {
      const backup = await studioApi.createBackup()
      setLastBackup(backup)
      setBackupResetKey((value) => value + 1)
      await loadBackups()
    } catch (caught) {
      setError(caught)
      throw caught
    } finally {
      setBackingUp(false)
    }
  }

  return <div className="db-backups"><div className="db-section-head"><div><p className="db-kicker">{DB.backups}</p><h2>{DB.backupsTitle}</h2><p>{DB.backupsLead}</p></div><div className="db-actions"><GlassActionButton onAction={handleBackup} pendingLabel={DB.backupPending} successLabel={DB.backupSuccess} errorLabel={DB.backupFailed} resetKey={backupResetKey}>{DB.backUpNow}</GlassActionButton><GlassButton size="md" onClick={() => void loadBackups()} disabled={loading}>{DB.refresh}</GlassButton></div></div>{error !== null && <Notice tone="crit" title={sessionExpired(error) ? DB.sessionExpiredTitle : undefined}>{sessionExpired(error) ? DB.sessionExpired : DB.backupFailed}<div className="db-actions"><GlassButton size="sm" onClick={() => void loadBackups()}>{DB.retry}</GlassButton></div></Notice>}{lastBackup && <Notice tone="good">{DB.statusBackup} {lastBackup.name}</Notice>}{loading && !backups.length ? <div className="db-loading" role="status"><span className="db-spinner" aria-hidden /><p>{DB.loading}</p></div> : <div className="db-backup-list">{backups.length ? backups.map((backup) => <div className="db-backup-row" key={backup.id}><div><strong className="db-mono">{backup.name}</strong><p>{dateLabel(backup.at)} · {backup.trigger === 'before_write' ? DB.backupTriggerBeforeWrite : DB.backupTriggerManual}</p></div><div className="db-actions"><span className="db-mono">{formatSize(backup.size)}</span><GlassButton asChild size="sm"><a href={studioApi.backupDownloadUrl(backup.id)} download>{DB.download}</a></GlassButton></div></div>) : <div className="db-empty"><h3>{DB.noBackups}</h3><p>{DB.noBackupsDetail}</p></div>}</div>}<Notice tone="info">{DB.restoreNote}</Notice></div>
}

function WriteDialog({ onClose, onConfirm }: { onClose: () => void; onConfirm: () => void }) { return <GlassDialog open onOpenChange={(open) => !open && onClose()}><GlassDialogContent><GlassDialogTitle>{DB.writeConfirmTitle}</GlassDialogTitle><GlassDialogDescription>{DB.writeConfirmDescription}</GlassDialogDescription><GlassSlideToConfirm onConfirm={async () => { onConfirm() }} pendingLabel={DB.writeConfirmPending} successLabel={DB.writeConfirmSuccess} resetAfter={600} shimmer={false}>{DB.writeConfirmInstruction}</GlassSlideToConfirm><GlassDialogFooter><GlassDialogClose onClick={onClose}>{DB.cancel}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog> }

function RowDialog({ columns, row, showSensitive, onClose }: { columns: string[]; row: unknown[]; showSensitive: boolean; onClose: () => void }) { return <GlassDialog open onOpenChange={(open) => !open && onClose()}><GlassDialogContent><GlassDialogTitle>{DB.rowDetails}</GlassDialogTitle><GlassDialogDescription>{DB.sensitiveDescription}</GlassDialogDescription><div className="db-row-details">{row.map((value, index) => <div key={index}><span className="db-mono">{columns[index] ?? index + 1}</span><span className="db-mono">{mask(columns[index] ?? String(index + 1), value, showSensitive)}</span></div>)}</div><GlassDialogFooter><GlassDialogClose onClick={onClose}>{DB.close}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog> }

function downloadFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 500)
}

function formatSql(sql: string) { return sql.replace(/\s+/g, ' ').replace(/\s*;\s*$/, ';').trim() }
