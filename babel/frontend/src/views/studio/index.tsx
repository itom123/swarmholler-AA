import { useCallback, useDeferredValue, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { GlassButton, GlassSlideToConfirm } from '@/components/liquid-glass'
import Switch from '@/components/liquid-glass/controls/Switch'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { toast } from '@/app/toast'
import { DB } from '@/copy/studio'
import { copyWithToast } from '@/library/clipboard'
import { createStudioApi, StudioApiError, type Backup, type QueryResponse, type RowFilterOperator, type RowsResponse, type SchemaObject, type SchemaResponse } from '@/library/studio-api'
import { formatSize } from '@/proto/store'
import { ActionButton } from '@/ui/ActionButton'
import { InlineField } from '@/ui/GlassField'
import { GlassStrip } from '@/ui/GlassStrip'
import { Chip, Empty, Facts, Notice, Panel, Stamp } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { INK } from '@/ui/tones'
import './studio.css'

const api = createStudioApi()
const PAGE_SIZE = 50
const ROW_LIMIT = 500

type Tab = 'structure' | 'browse' | 'sql' | 'backups'
type Row = { columns: string[]; row: unknown[] }

const shown = (value: unknown) => (value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value))
const messageOf = (error: unknown) => (error instanceof StudioApiError && DB.errors[error.code]) || (error instanceof Error ? error.message : String(error))
const isTable = (object: SchemaObject) => object.type === 'table' || object.type === 'view'
const isSearch = (object: SchemaObject) => !!object.virtual || object.name.startsWith('items_fts')

export function DatabaseStudio() {
  const [tab, setTab] = useState<Tab>('structure')
  const [schema, setSchema] = useState<SchemaResponse | null>(null)
  const [failed, setFailed] = useState(false)
  const [table, setTable] = useState('items')
  const [reveal, setReveal] = useState(false)

  const load = useCallback(async () => {
    setFailed(false)
    try { setSchema(await api.schema()) } catch { setFailed(true) }
  }, [])
  useEffect(() => { void load() }, [load])

  if (!schema) return <Panel><Empty title={failed ? DB.failed : DB.loading} action={failed && <GlassButton size="md" onClick={() => void load()}>{DB.retry}</GlassButton>} /></Panel>
  const browse = (name: string) => { setTable(name); setTab('browse') }
  return (
    <>
      <div className="db-tabs">
        <GlassStrip aria-label={DB.sections} value={tab} onValueChange={(next: Tab) => setTab(next)} size="md" options={[{ value: 'structure', label: DB.structure }, { value: 'browse', label: DB.browse }, { value: 'sql', label: DB.sql }, { value: 'backups', label: DB.backups }]} />
      </div>
      {tab === 'structure' && <Structure objects={schema.objects} onBrowse={browse} />}
      {tab === 'browse' && <Browse key={table} objects={schema.objects.filter(isTable)} table={table} onTable={setTable} reveal={reveal} onReveal={setReveal} />}
      {tab === 'sql' && <Sql reveal={reveal} />}
      {tab === 'backups' && <Backups />}
    </>
  )
}

function Structure({ objects, onBrowse }: { objects: SchemaObject[]; onBrowse: (table: string) => void }) {
  const [picked, setPicked] = useState('items')
  const groups = [
    { title: DB.groups.table, list: objects.filter((object) => isTable(object) && !isSearch(object)) },
    { title: DB.groups.index, list: objects.filter((object) => object.type === 'index' && !isSearch(object)) },
    { title: DB.groups.trigger, list: objects.filter((object) => object.type === 'trigger' && !isSearch(object)) },
    { title: DB.groups.search, list: objects.filter(isSearch) },
  ].filter((group) => group.list.length > 0)
  const object = objects.find((entry) => entry.name === picked) ?? objects[0]
  return (
    <div className="db-split">
      <Panel className="db-list">
        <nav aria-label={DB.objects}>
          {groups.map((group, index) => (
            <details key={group.title} open={index === 0 || group.list.some((entry) => entry.name === picked)}>
              <summary>{group.title}<span className="mono">{group.list.length}</span></summary>
              {group.list.map((entry) => (
                <button key={entry.name} type="button" className="db-object" title={entry.name} aria-current={entry.name === object?.name || undefined} onClick={() => setPicked(entry.name)}>
                  <span>{entry.name}</span>
                  {entry.rows != null && <span className="mono">{entry.rows.toLocaleString('en-GB')}</span>}
                </button>
              ))}
            </details>
          ))}
        </nav>
      </Panel>
      {object && <div className="db-detail"><ObjectDetail object={object} onBrowse={onBrowse} /></div>}
    </div>
  )
}

function ObjectDetail({ object, onBrowse }: { object: SchemaObject; onBrowse: (table: string) => void }) {
  const { columns = [], foreign_keys: keys = [], indexes = [], sql } = object
  return (
    <>
      {columns.length > 0 && (
        <Panel title={object.name} actions={isTable(object) && <GlassButton size="md" onClick={() => onBrowse(object.name)}>{DB.browseRows}</GlassButton>}>
          <Table head={[DB.column, DB.type, DB.required, DB.defaultValue]}>
            {columns.map((column) => (
              <tr key={column.name}>
                <td><span className="db-name">{column.name}{!!Number(column.pk) && <Chip tone="accent">{DB.key}</Chip>}</span></td>
                <td className="mono">{column.type.toLowerCase()}</td>
                <td>{Number(column.notnull) ? DB.yes : ''}</td>
                <td className="mono">{shown(column.default)}</td>
              </tr>
            ))}
          </Table>
        </Panel>
      )}
      {keys.length > 0 && (
        <Panel title={DB.foreignKeys}>
          <Table head={[DB.column, DB.references, DB.onUpdate, DB.onDelete]}>
            {keys.map((key) => <tr key={`${key.from}-${key.table}`}><td>{key.from}</td><td className="mono">{key.table}.{key.to}</td><td>{key.on_update.toLowerCase()}</td><td>{key.on_delete.toLowerCase()}</td></tr>)}
          </Table>
        </Panel>
      )}
      {indexes.length > 0 && (
        <Panel title={DB.indexes}>
          <Table head={[DB.indexes, DB.columns, '']}>
            {indexes.map((index) => <tr key={index.name}><td>{index.name}</td><td className="mono">{index.columns.join(', ')}</td><td>{Number(index.unique) ? <Chip>{DB.unique}</Chip> : ''}</td></tr>)}
          </Table>
        </Panel>
      )}
      {sql && (
        <Panel title={columns.length ? DB.createSql : object.name} actions={<GlassButton size="md" onClick={() => void copyWithToast(sql, DB.copied)}>{DB.copySql}</GlassButton>}>
          <pre className="db-code" tabIndex={0}>{sql}</pre>
        </Panel>
      )}
    </>
  )
}

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return <div className="librarian-table-scroll"><table className="db-table"><thead><tr>{head.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}

type BrowseProps = { objects: SchemaObject[]; table: string; onTable: (table: string) => void; reveal: boolean; onReveal: (reveal: boolean) => void }

function Browse({ objects, table, onTable, reveal, onReveal }: BrowseProps) {
  const names = objects.find((object) => object.name === table)?.columns?.map((column) => column.name) ?? []
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState<{ column: string; direction: 'asc' | 'desc' } | null>(null)
  const [column, setColumn] = useState(names[0] ?? '')
  const [operator, setOperator] = useState<RowFilterOperator>('contains')
  const [value, setValue] = useState('')
  const [data, setData] = useState<RowsResponse | null>(null)
  const [error, setError] = useState('')
  const [row, setRow] = useState<Row | null>(null)
  const needsValue = operator !== 'is_null' && operator !== 'not_null'
  const wanted = useSettled(value)
  const filtering = !needsValue || wanted !== ''

  const load = useCallback(async () => {
    try {
      setData(await api.rows(table, { page, pageSize: PAGE_SIZE, sort: sort?.column, direction: sort?.direction, filter: filtering ? { column, operator, value: wanted } : null, reveal }))
      setError('')
    } catch (failure) { setError(messageOf(failure)) }
  }, [table, page, sort, filtering, column, operator, wanted, reveal])
  useEffect(() => { void load() }, [load])
  useEffect(() => setPage(1), [column, operator, wanted])

  const save = async (format: 'csv' | 'json') => {
    try {
      const { blob, filename } = await api.export({ format, table, reveal })
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = filename
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 500)
    } catch (failure) { toast.error(messageOf(failure)) }
  }
  const choices = (Object.entries(DB.operators) as [RowFilterOperator, string][]).map(([key, label]) => ({ value: key, label }))
  return (
    <Panel>
      <div className="db-filter">
        <GlassSelect label={DB.table} value={table} onValueChange={(next) => next && onTable(next)} options={objects.map((object) => ({ value: object.name, label: object.name }))} />
        <GlassSelect label={DB.column} value={column} onValueChange={(next) => next && setColumn(next)} options={names.map((name) => ({ value: name, label: name }))} />
        <GlassSelect label={DB.operator} value={operator} onValueChange={(next) => next && setOperator(next as RowFilterOperator)} options={choices} />
        {needsValue && <InlineField label={DB.value} name="db-value" value={value} onChange={setValue} />}
        <MoreMenu
          label={DB.more}
          entries={[
            { label: DB.refresh, onSelect: () => void load() },
            { label: reveal ? DB.conceal : DB.reveal, onSelect: () => onReveal(!reveal) },
            '-',
            { label: DB.exportCsv, onSelect: () => void save('csv') },
            { label: DB.exportJson, onSelect: () => void save('json') },
          ]}
        />
      </div>
      {error && <Notice tone="crit">{error}</Notice>}
      {data && (data.rows.length === 0 ? <Empty title={DB.noRows} /> : (
        <div data-paged="">
          <Grid
            columns={data.columns}
            rows={data.rows}
            masked={data.masked}
            sort={sort}
            onSort={(name) => { setSort({ column: name, direction: sort?.column === name && sort.direction === 'asc' ? 'desc' : 'asc' }); setPage(1) }}
            onRow={(cells) => setRow({ columns: data.columns, row: cells })}
          />
          <ListPager page={page} pages={Math.max(1, Math.ceil(data.total / PAGE_SIZE))} step={(dir) => setPage(page + dir)} label={DB.pages} />
        </div>
      ))}
      {row && <RowDialog {...row} masked={data?.masked ?? []} onClose={() => setRow(null)} />}
    </Panel>
  )
}

function useSettled(value: string, wait = 250) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), wait)
    return () => window.clearTimeout(timer)
  }, [value, wait])
  return useDeferredValue(settled)
}

type GridProps = { columns: string[]; rows: unknown[][]; masked?: string[]; sort?: { column: string; direction: 'asc' | 'desc' } | null; onSort?: (column: string) => void; onRow?: (row: unknown[]) => void }

const cell = (column: string, value: unknown, masked: readonly string[]) => (masked.includes(column) && value !== null ? DB.masked : shown(value))

function Grid({ columns, rows, masked = [], sort, onSort, onRow }: GridProps) {
  return (
    <div className="librarian-table-scroll">
      <table className="db-table db-grid">
        <thead>
          <tr>
            {columns.map((name) => {
              const up = sort?.column === name && sort.direction === 'asc'
              return (
                <th key={name} scope="col" aria-sort={sort?.column === name ? (up ? 'ascending' : 'descending') : undefined}>
                  {onSort ? <button type="button" title={up ? DB.sortDown(name) : DB.sortUp(name)} onClick={() => onSort(name)}>{name}{sort?.column === name && <span aria-hidden>{up ? ' ↑' : ' ↓'}</span>}</button> : name}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} {...(onRow && { tabIndex: 0, 'data-row': '', onClick: () => onRow(row), onKeyDown: (event: KeyboardEvent) => { if (event.key === 'Enter') onRow(row) } })}>
              {row.map((value, at) => <td key={at}>{cell(columns[at] ?? '', value, masked)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function RowDialog({ columns, row, masked, onClose }: Row & { masked: readonly string[]; onClose: () => void }) {
  return (
    <GlassDialog open onOpenChange={(open: boolean) => !open && onClose()}>
      <GlassDialogContent>
        <GlassDialogTitle>{DB.rowTitle}</GlassDialogTitle>
        <div className="file-info"><Facts rows={columns.map((name, at) => [name, cell(name, row[at], masked)] as const)} /></div>
        <GlassDialogFooter><GlassDialogClose>{DB.close}</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

const tidySql = (sql: string) => sql.replace(/\s+/g, ' ').replace(/ (from|where|group by|having|order by|limit|(?:left |inner |cross )?join|set|values)\b/gi, '\n$1').trim()

function Sql({ reveal }: { reveal: boolean }) {
  const [sql, setSql] = useState(DB.starter)
  const [picked, setPicked] = useState('')
  const [write, setWrite] = useState(false)
  const [asking, setAsking] = useState(false)
  const [result, setResult] = useState<QueryResponse | null>(null)
  const [error, setError] = useState('')
  const buttons = useRef<HTMLDivElement>(null)
  const source = picked.trim() || sql

  const run = async () => {
    setError('')
    setResult(null)
    try { setResult(await api.query({ sql: source, mode: write ? 'write' : 'read', confirm_write: write, max_rows: ROW_LIMIT, reveal })) } catch (failure) {
      setError(messageOf(failure))
      throw failure
    }
  }
  const count = result && (result.mode === 'write' ? DB.changed(result.changes ?? 0, result.elapsed_ms) : DB.returned(result.row_count ?? 0, result.elapsed_ms))
  return (
    <>
      <Panel title={DB.sql} actions={<Switch checked={write} onChange={(on) => (on ? setAsking(true) : setWrite(false))} label={DB.writeMode} labelSide="left" color="#c97704" />}>
        {write && <Notice tone="warn">{DB.writeOn}</Notice>}
        <textarea
          className="ta db-editor"
          aria-label={DB.statement}
          aria-keyshortcuts="Control+Enter Meta+Enter"
          value={sql}
          rows={Math.min(18, Math.max(7, sql.split('\n').length + 1))}
          spellCheck={false}
          onChange={(event) => { setSql(event.target.value); setPicked('') }}
          onSelect={({ currentTarget: { selectionStart, selectionEnd } }) => setPicked(sql.slice(selectionStart, selectionEnd))}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' || (!event.ctrlKey && !event.metaKey)) return
            event.preventDefault()
            buttons.current?.querySelector('button')?.click()
          }}
        />
        <div className="db-actions" ref={buttons}>
          <ActionButton size="lg" material="tinted" className={INK} onAction={run} pendingLabel={DB.running} successLabel={DB.ran} errorLabel={DB.notRun} resetKey={source} disabled={!source.trim()}>{picked.trim() ? DB.runSelection : DB.run}</ActionButton>
          <MoreMenu label={DB.moreSql} entries={[{ label: DB.format, onSelect: () => setSql(tidySql(sql)) }]} />
        </div>
        {error && <Notice tone="crit">{error}</Notice>}
      </Panel>
      {result && (
        <Panel title={DB.result} actions={<span className="librarian-muted">{count}</span>}>
          {result.backup && <Notice tone="good">{DB.backupMade(result.backup.name)}</Notice>}
          {result.truncated && <Notice tone="warn">{DB.cut}</Notice>}
          {result.rows?.length ? <Grid columns={result.columns ?? []} rows={result.rows} masked={result.masked} /> : result.mode === 'read' && <Empty title={DB.noRows} />}
        </Panel>
      )}
      {asking && (
        <GlassDialog open onOpenChange={(open: boolean) => !open && setAsking(false)}>
          <GlassDialogContent>
            <GlassDialogTitle>{DB.writeMode}</GlassDialogTitle>
            <GlassDialogDescription>{DB.writeText}</GlassDialogDescription>
            <GlassSlideToConfirm onConfirm={async () => { setWrite(true); setAsking(false) }} pendingLabel={DB.turningOn} successLabel={DB.turnedOn} resetAfter={600} shimmer={false}>{DB.writeSlide}</GlassSlideToConfirm>
            <GlassDialogFooter><GlassDialogClose>{DB.cancel}</GlassDialogClose></GlassDialogFooter>
          </GlassDialogContent>
        </GlassDialog>
      )}
    </>
  )
}

function Backups() {
  const [backups, setBackups] = useState<Backup[] | null>(null)
  const [failed, setFailed] = useState(false)
  const load = useCallback(async () => {
    setFailed(false)
    try { setBackups(await api.backups()) } catch { setFailed(true) }
  }, [])
  useEffect(() => { void load() }, [load])
  const backUp = async () => {
    await api.createBackup()
    await load()
  }
  return (
    <Panel title={DB.backups} actions={<ActionButton size="md" material="tinted" className={INK} onAction={backUp} pendingLabel={DB.backingUp} successLabel={DB.backedUp} errorLabel={DB.notBackedUp}>{DB.backUp}</ActionButton>}>
      {failed ? <Empty title={DB.failed} action={<GlassButton size="md" onClick={() => void load()}>{DB.retry}</GlassButton>} /> : !backups ? <Empty title={DB.loading} /> : backups.length === 0 ? <Empty title={DB.noBackups} /> : (
        <div className="librarian-table-scroll">
          <table className="librarian-table">
            <thead><tr><th scope="col">{DB.created}</th><th scope="col">{DB.reason}</th><th scope="col">{DB.size}</th><th /></tr></thead>
            <tbody>
              {backups.map((backup) => (
                <tr key={backup.id}>
                  <td title={backup.name}><span className="item-cell__title"><Stamp at={backup.at < 1e10 ? backup.at * 1000 : backup.at} /></span></td>
                  <td>{backup.trigger === 'before_write' ? DB.beforeWrite : DB.manual}</td>
                  <td>{formatSize(backup.size)}</td>
                  <td><GlassButton asChild size="md"><a href={api.backupDownloadUrl(backup.id)} download>{DB.download}</a></GlassButton></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
