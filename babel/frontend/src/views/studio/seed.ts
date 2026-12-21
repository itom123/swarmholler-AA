import type { State, Item, User, WaitlistRequest, Backup } from '@/proto/store'
import { fakeSha } from '@/proto/store'

const PASSWORD_HASH = '$argon2id$v=19$m=65536,t=3,p=4$c3ludGhldGlj$c3ludGhldGljaGFzaA'
const nowIso = (ms: number) => new Date(ms).toISOString()
const tokenHash = (seed: string) => fakeSha(`token:${seed}`)
const json = (value: unknown) => JSON.stringify(value)

function insert(table: string, columns: string[], values: unknown[]) {
  const quote = (value: unknown) => {
    if (value === null || value === undefined) return 'NULL'
    if (typeof value === 'number') return String(value)
    return `'${String(value).replaceAll("'", "''")}'`
  }
  return `INSERT INTO ${table} (${columns.join(', ')}) VALUES (${values.map(quote).join(', ')});`
}

export function seedSql(state: State): string {
  const statements: string[] = []
  for (const user of state.users) {
    statements.push(insert('users', ['id', 'username', 'email', 'display_name', 'password_hash', 'role', 'status', 'bio', 'show_on_public_items', 'created_at', 'updated_at', 'last_login_at'], [
      user.id, user.username, user.email, user.displayName, PASSWORD_HASH, user.role, user.status, user.bio, user.showOnPublic ? 1 : 0, nowIso(user.createdAt), nowIso(user.createdAt), user.lastLoginAt ? nowIso(user.lastLoginAt) : null,
    ]))
  }
  for (const request of state.waitlist) {
    statements.push(insert('waitlist_requests', ['id', 'display_name', 'email', 'desired_username', 'note', 'email_verified', 'status', 'created_at', 'updated_at', 'reviewed_by', 'reviewed_at', 'decision_note', 'invite_sent_at'], [
      request.id, request.displayName, request.email, request.desiredUsername, request.note, request.emailVerified ? 1 : 0, request.status, nowIso(request.createdAt), nowIso(request.reviewedAt ?? request.createdAt), request.reviewedAt ? 1 : null, request.reviewedAt ? nowIso(request.reviewedAt) : null, request.decisionNote, request.invitation ? nowIso(request.invitation.createdAt) : null,
    ]))
    if (request.invitation) {
      statements.push(insert('invitations', ['id', 'waitlist_id', 'email', 'token_hash', 'expires_at', 'used_at', 'created_by', 'created_at'], [
        request.id + 1000, request.id, request.email, tokenHash(request.invitation.token), nowIso(request.invitation.expiresAt), request.invitation.usedAt ? nowIso(request.invitation.usedAt) : null, 1, nowIso(request.invitation.createdAt),
      ]))
    }
  }
  for (const user of state.users) {
    statements.push(insert('sessions', ['id', 'user_id', 'token_hash', 'created_at', 'expires_at', 'absolute_expires_at', 'last_seen_at', 'user_agent', 'revoked_at'], [
      user.id + 2000, user.id, tokenHash(`session-${user.id}`), nowIso(user.lastLoginAt ?? user.createdAt), nowIso((user.lastLoginAt ?? user.createdAt) + 7 * 86400000), nowIso((user.lastLoginAt ?? user.createdAt) + 30 * 86400000), nowIso(user.lastLoginAt ?? user.createdAt), 'Synthetic browser', null,
    ]))
  }
  for (const item of state.items) {
    statements.push(itemSql(item))
    statements.push(insert('item_files', ['id', 'item_id', 'storage_key', 'original_filename', 'extension', 'mime_type', 'size_bytes', 'sha256', 'page_count', 'cover_key', 'created_at'], [
      `file-${item.id}`, item.id, `vault/${item.id}/original.${item.file.ext}`, item.file.name, item.file.ext, item.file.mime, item.file.size, item.file.sha256, item.file.pages, null, nowIso(item.createdAt),
    ]))
    statements.push(insert('enrichment_jobs', ['id', 'item_id', 'status', 'attempts', 'max_attempts', 'worker_id', 'lease_expires_at', 'available_at', 'last_error_code', 'last_error_text', 'model', 'input_chars', 'input_tokens', 'output_tokens', 'created_at', 'started_at', 'finished_at'], [
      item.job.id, item.id, item.job.state === 'extracting' || item.job.state === 'enriching' ? 'running' : item.job.state === 'needs_review' ? 'needs_review' : item.job.state, item.job.attempts, item.job.maxAttempts, item.job.state === 'queued' ? null : 'synthetic-worker', null, nowIso(item.createdAt), item.job.errorCode, item.job.errorCode ? 'Synthetic readable-file error' : null, state.settings.llmEnabled ? state.worker.model : null, 12000, 3000, 800, nowIso(item.createdAt), item.job.startedAt ? nowIso(item.job.startedAt) : null, item.job.finishedAt ? nowIso(item.job.finishedAt) : null,
    ]))
    if (item.suggestion) {
      statements.push(insert('enrichment_suggestions', ['item_id', 'job_id', 'payload', 'confidence', 'source', 'model', 'generated_at', 'accepted_at'], [
        item.id, item.job.id, json(item.suggestion.fields), json(item.suggestion.confidence), item.suggestion.source, item.suggestion.source === 'model' ? state.worker.model : null, nowIso(item.suggestion.generatedAt), item.suggestion.acceptedAt ? nowIso(item.suggestion.acceptedAt) : null,
      ]))
    }
  }
  for (const mail of state.outbox) statements.push(insert('email_outbox', ['id', 'idempotency_key', 'template', 'recipient', 'vars_json', 'status', 'attempts', 'provider_message_id', 'last_error', 'created_at', 'sent_at', 'next_attempt_at'], [mail.id, `outbox-${mail.id}`, mail.template, mail.recipient, json(mail.vars), mail.status, 0, null, null, nowIso(mail.createdAt), mail.status === 'sent' ? nowIso(mail.createdAt) : null, null]))
  for (const audit of state.audit) statements.push(insert('audit_log', ['id', 'actor_user_id', 'action', 'target_type', 'target_id', 'detail_json', 'created_at'], [audit.id, state.users.find((u) => u.displayName === audit.actor)?.id ?? null, audit.action, audit.target.split(' ')[0] ?? null, audit.target.split(' ').slice(1).join(' ') || null, json({ synthetic: true }), nowIso(audit.at)]))
  statements.push(insert('worker_heartbeats', ['worker_id', 'version', 'model_label', 'last_seen', 'state', 'current_job_id'], ['synthetic-worker', state.worker.version, state.worker.model, nowIso(state.worker.lastHeartbeat), state.worker.online ? 'idle' : 'offline', null]))
  // Settings rows come from the schema's own INSERT OR IGNORE seeds (keys are allowlisted by CHECK).
  return statements.join('\n')
}

function itemSql(item: Item) {
  const m = item.meta
  return insert('items', ['id', 'owner_id', 'kind', 'title', 'subtitle', 'authors', 'language', 'year', 'publisher', 'isbn', 'journal_name', 'issn', 'volume', 'issue', 'pages', 'doi', 'abstract', 'keywords', 'subjects', 'description', 'extra', 'visibility', 'metadata_state', 'published_at', 'created_at', 'updated_at', 'deleted_at'], [
    item.id, item.ownerId, item.kind, m.title, m.subtitle, json(m.authors), m.language, m.year, m.publisher, m.isbn, m.journalName, m.issn, m.volume, m.issue, m.pages, m.doi, m.abstract, json(m.keywords), json(m.subjects), m.description, json({ synthetic: true }), item.visibility, item.job.state === 'succeeded' ? 'ready' : item.job.state === 'needs_review' ? 'review' : item.job.state === 'failed' ? 'failed' : item.job.state === 'enriching' || item.job.state === 'extracting' ? 'enriching' : 'queued', item.publishedAt ? nowIso(item.publishedAt) : null, nowIso(item.createdAt), nowIso(item.updatedAt), item.deletedAt ? nowIso(item.deletedAt) : null,
  ])
}

export function backupLabel(backup: Backup) {
  return backup.trigger === 'before_write' ? 'before_write' : 'manual'
}
