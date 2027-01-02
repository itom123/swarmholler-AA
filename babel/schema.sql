PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS users (
  id                   INTEGER PRIMARY KEY,
  username             TEXT NOT NULL COLLATE NOCASE UNIQUE,
  email                TEXT NOT NULL COLLATE NOCASE UNIQUE,
  display_name         TEXT NOT NULL,
  password_hash        TEXT NOT NULL,
  role                 TEXT NOT NULL DEFAULT 'member'
                       CHECK (role IN ('member', 'admin')),
  status               TEXT NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'suspended')),
  bio                  TEXT,
  show_on_public_items INTEGER NOT NULL DEFAULT 1
                       CHECK (show_on_public_items IN (0, 1)),
  created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  last_login_at        TEXT,
  suspended_at         TEXT,
  account_scope        TEXT NOT NULL DEFAULT 'library' CHECK (account_scope IN ('library','shared')),
  suspended_by         INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS users_status_role ON users(status, role);
CREATE INDEX IF NOT EXISTS users_created ON users(created_at DESC);

CREATE TABLE IF NOT EXISTS user_live_limits (
  user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  daily_limit  INTEGER NOT NULL CHECK (daily_limit BETWEEN 0 AND 1000),
  updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_by   INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS deep_rules (
  id                INTEGER PRIMARY KEY CHECK (id = 1),
  search_enabled    INTEGER NOT NULL DEFAULT 1 CHECK (search_enabled IN (0, 1)),
  daily_nanodollars INTEGER NOT NULL DEFAULT 1000000000 CHECK (daily_nanodollars BETWEEN 0 AND 100000000000),
  updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_by        INTEGER REFERENCES users(id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO deep_rules(id) VALUES (1);

CREATE TABLE IF NOT EXISTS deep_searches (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  at          TEXT NOT NULL,
  nanodollars INTEGER NOT NULL CHECK (nanodollars >= 0),
  results     INTEGER,
  duration_ms INTEGER,
  outcome     TEXT NOT NULL DEFAULT 'running' CHECK (outcome IN ('running', 'ok', 'refused', 'failed'))
);
CREATE INDEX IF NOT EXISTS deep_searches_by_member ON deep_searches(user_id, at);
CREATE INDEX IF NOT EXISTS deep_searches_by_time ON deep_searches(at);

CREATE TABLE IF NOT EXISTS guides_seen (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  guide   TEXT NOT NULL CHECK (guide IN ('deep-index')),
  seen_at TEXT NOT NULL,
  PRIMARY KEY (user_id, guide)
);

CREATE TABLE IF NOT EXISTS upload_sessions (
  id                    TEXT PRIMARY KEY,
  owner_id              INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind                  TEXT NOT NULL CHECK (kind IN ('book', 'journal')),
  original_filename     TEXT NOT NULL,
  declared_size_bytes   INTEGER NOT NULL CHECK (declared_size_bytes > 0),
  received_bytes        INTEGER NOT NULL DEFAULT 0
                        CHECK (received_bytes >= 0 AND received_bytes <= declared_size_bytes),
  chunk_size_bytes      INTEGER NOT NULL CHECK (chunk_size_bytes > 0),
  temp_storage_key      TEXT NOT NULL UNIQUE,
  metadata_json         TEXT NOT NULL DEFAULT '{}'
                        CHECK (json_valid(metadata_json) AND json_type(metadata_json) = 'object'),
  visibility            TEXT NOT NULL DEFAULT 'private'
                        CHECK (visibility IN ('private', 'public')),
  state                 TEXT NOT NULL DEFAULT 'initiated'
                        CHECK (state IN ('initiated', 'uploading', 'completing', 'completed', 'aborted', 'expired', 'failed')),
  expires_at            TEXT NOT NULL,
  item_id              TEXT,
  created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  completed_at          TEXT,
  FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS upload_sessions_owner_state
  ON upload_sessions(owner_id, state, created_at DESC);
CREATE INDEX IF NOT EXISTS upload_sessions_expiry
  ON upload_sessions(expires_at) WHERE state IN ('initiated', 'uploading', 'completing');
CREATE UNIQUE INDEX IF NOT EXISTS upload_sessions_one_active_per_owner_file
  ON upload_sessions(owner_id, original_filename, declared_size_bytes)
  WHERE state IN ('initiated', 'uploading', 'completing');

CREATE TABLE IF NOT EXISTS product_access (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  product TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('locked','pending','rejected','granted')),
  PRIMARY KEY(user_id, product)
);

CREATE TABLE IF NOT EXISTS account_limits (
  bucket TEXT PRIMARY KEY,
  expires INTEGER NOT NULL,
  hits INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS waitlist_requests (
  id                INTEGER PRIMARY KEY,
  display_name      TEXT NOT NULL,
  email             TEXT NOT NULL COLLATE NOCASE,
  desired_username  TEXT NOT NULL COLLATE NOCASE,
  note              TEXT,
  email_verified    INTEGER NOT NULL DEFAULT 0 CHECK (email_verified IN (0, 1)),
  status            TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn', 'registered', 'expired')),
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  reviewed_by       INTEGER REFERENCES users(id) ON DELETE SET NULL,
  reviewed_at       TEXT,
  decision_note     TEXT,
  invite_sent_at    TEXT,
  registered_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS waitlist_one_open_per_email
  ON waitlist_requests(email) WHERE status IN ('pending', 'approved');
CREATE INDEX IF NOT EXISTS waitlist_status_created
  ON waitlist_requests(status, created_at DESC);
CREATE INDEX IF NOT EXISTS waitlist_email ON waitlist_requests(email);

CREATE TABLE IF NOT EXISTS waitlist_tokens (
  id          INTEGER PRIMARY KEY,
  waitlist_id INTEGER NOT NULL REFERENCES waitlist_requests(id) ON DELETE CASCADE,
  purpose     TEXT NOT NULL CHECK (purpose IN ('email_verification', 'status')),
  token_hash  TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
  expires_at  TEXT NOT NULL,
  used_at     TEXT,
  last_used_at TEXT,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS waitlist_tokens_lookup
  ON waitlist_tokens(purpose, token_hash, expires_at);
CREATE INDEX IF NOT EXISTS waitlist_tokens_request
  ON waitlist_tokens(waitlist_id, purpose);

CREATE TABLE IF NOT EXISTS invitations (
  id            INTEGER PRIMARY KEY,
  waitlist_id   INTEGER NOT NULL REFERENCES waitlist_requests(id) ON DELETE CASCADE,
  email         TEXT NOT NULL COLLATE NOCASE,
  token_hash    TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
  expires_at    TEXT NOT NULL,
  used_at       TEXT,
  revoked_at    TEXT,
  created_by    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  supersedes_id INTEGER REFERENCES invitations(id) ON DELETE SET NULL,
  send_count    INTEGER NOT NULL DEFAULT 0 CHECK (send_count >= 0),
  last_sent_at  TEXT,
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS invitations_waitlist ON invitations(waitlist_id, created_at DESC);
CREATE INDEX IF NOT EXISTS invitations_expiry ON invitations(expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS invitations_one_active_per_request
  ON invitations(waitlist_id)
  WHERE used_at IS NULL AND revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS sessions (
  id                  INTEGER PRIMARY KEY,
  user_id             INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash          TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
  created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  expires_at          TEXT NOT NULL,
  absolute_expires_at TEXT NOT NULL,
  last_seen_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  user_agent          TEXT,
  revoked_at          TEXT
);

CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id, revoked_at);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at, absolute_expires_at);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash  TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
  expires_at  TEXT NOT NULL,
  used_at     TEXT,
  revoked_at  TEXT,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS password_reset_user ON password_reset_tokens(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS password_reset_expiry ON password_reset_tokens(expires_at);

CREATE TABLE IF NOT EXISTS email_change_requests (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  old_email   TEXT NOT NULL COLLATE NOCASE,
  new_email   TEXT NOT NULL COLLATE NOCASE,
  token_hash  TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
  status      TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending', 'verified', 'applied', 'expired', 'revoked')),
  expires_at  TEXT NOT NULL,
  verified_at TEXT,
  applied_at  TEXT,
  revoked_at  TEXT,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS email_change_one_pending_per_user
  ON email_change_requests(user_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS email_change_token_expiry
  ON email_change_requests(token_hash, expires_at);

CREATE TABLE IF NOT EXISTS items (
  id                TEXT PRIMARY KEY,
  owner_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  kind              TEXT NOT NULL CHECK (kind IN ('book', 'journal', 'document', 'media', 'image')),
  title             TEXT,
  subtitle          TEXT,
  authors           TEXT NOT NULL DEFAULT '[]'
                    CHECK (json_valid(authors) AND json_type(authors) = 'array'),
  language          TEXT,
  year              INTEGER CHECK (year IS NULL OR (year BETWEEN 1000 AND 2100)),
  publisher         TEXT,
  isbn              TEXT,
  journal_name      TEXT,
  issn              TEXT,
  volume            TEXT,
  issue             TEXT,
  pages             TEXT,
  doi               TEXT,
  abstract          TEXT,
  keywords          TEXT NOT NULL DEFAULT '[]'
                    CHECK (json_valid(keywords) AND json_type(keywords) = 'array'),
  subjects          TEXT NOT NULL DEFAULT '[]'
                    CHECK (json_valid(subjects) AND json_type(subjects) = 'array'),
  description       TEXT,
  extra             TEXT NOT NULL DEFAULT '{}'
                    CHECK (json_valid(extra) AND json_type(extra) = 'object'),
  visibility        TEXT NOT NULL DEFAULT 'private'
                    CHECK (visibility IN ('private', 'public')),
  metadata_state    TEXT NOT NULL DEFAULT 'draft'
                    CHECK (metadata_state IN ('draft', 'queued', 'enriching', 'review', 'ready', 'failed')),
  published_at      TEXT,
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  deleted_at        TEXT,
  deleted_by        INTEGER REFERENCES users(id) ON DELETE SET NULL,
  moderated_at      TEXT,
  moderation_note   TEXT,
  purge_after       TEXT
);

CREATE INDEX IF NOT EXISTS items_owner_created
  ON items(owner_id, created_at DESC);
CREATE INDEX IF NOT EXISTS items_public_published
  ON items(visibility, published_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS items_metadata_state
  ON items(metadata_state, updated_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS items_purge_after
  ON items(purge_after) WHERE deleted_at IS NOT NULL AND purge_after IS NOT NULL;
CREATE INDEX IF NOT EXISTS items_moderated
  ON items(moderated_at DESC) WHERE moderated_at IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS items_web_pages_stay_private
BEFORE UPDATE OF visibility ON items
WHEN NEW.visibility = 'public' AND json_extract(NEW.extra, '$.web_page.address') IS NOT NULL
BEGIN
  SELECT RAISE(IGNORE);
END;

CREATE TABLE IF NOT EXISTS item_files (
  id                 TEXT PRIMARY KEY,
  item_id            TEXT NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
  storage_key        TEXT NOT NULL UNIQUE,
  original_filename  TEXT NOT NULL,
  extension          TEXT NOT NULL,
  mime_type          TEXT NOT NULL,
  size_bytes         INTEGER NOT NULL CHECK (size_bytes > 0),
  sha256             TEXT NOT NULL CHECK (length(sha256) = 64),
  page_count         INTEGER CHECK (page_count IS NULL OR page_count >= 0),
  cover_key          TEXT,
  cover_mime_type    TEXT,
  cover_size_bytes   INTEGER CHECK (cover_size_bytes IS NULL OR cover_size_bytes > 0),
  cover_sha256       TEXT CHECK (cover_sha256 IS NULL OR length(cover_sha256) = 64),
  cover_width        INTEGER CHECK (cover_width IS NULL OR cover_width > 0),
  cover_height       INTEGER CHECK (cover_height IS NULL OR cover_height > 0),
  cover_created_at   TEXT,
  created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS item_files_sha256 ON item_files(sha256);
CREATE INDEX IF NOT EXISTS item_files_item ON item_files(item_id);

CREATE TABLE IF NOT EXISTS kept_books (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  details TEXT NOT NULL DEFAULT '{}'
          CHECK (json_valid(details) AND json_type(details) = 'object'),
  kept_at TEXT NOT NULL,
  PRIMARY KEY (user_id, item_id)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS kept_books_item ON kept_books(item_id);

CREATE TABLE IF NOT EXISTS file_sums (
  sha256 TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  md5    TEXT NOT NULL CHECK (length(md5) = 32)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS file_sums_md5 ON file_sums(md5);

CREATE TABLE IF NOT EXISTS file_editions (
  sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
  next   TEXT NOT NULL CHECK (length(next) = 64),
  PRIMARY KEY (sha256, next)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS reading_room_assets (
  asset_id         TEXT PRIMARY KEY,
  item_id          TEXT NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
  source           TEXT NOT NULL CHECK (source IN ('local_manifest', 'google_drive')),
  drive_file_id    TEXT UNIQUE,
  relative_path    TEXT NOT NULL UNIQUE,
  original_filename TEXT NOT NULL,
  collection       TEXT,
  asset_role       TEXT,
  extension        TEXT NOT NULL,
  bytes            INTEGER NOT NULL CHECK (bytes > 0),
  sha256           TEXT NOT NULL CHECK (length(sha256) = 64),
  md5              TEXT,
  source_container TEXT,
  source_member    TEXT,
  remote_modified_time TEXT,
  remote_version   TEXT,
  imported_at      TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS reading_room_assets_drive ON reading_room_assets(drive_file_id);
CREATE INDEX IF NOT EXISTS reading_room_assets_sha ON reading_room_assets(sha256);
CREATE INDEX IF NOT EXISTS reading_room_assets_collection ON reading_room_assets(collection);

CREATE TABLE IF NOT EXISTS reading_room_remote_files (
  drive_file_id    TEXT PRIMARY KEY,
  relative_path    TEXT NOT NULL,
  parent_id        TEXT,
  name             TEXT NOT NULL,
  mime_type        TEXT NOT NULL,
  size_bytes       INTEGER,
  md5              TEXT,
  sha256           TEXT,
  version          TEXT,
  modified_time    TEXT,
  created_time     TEXT,
  web_view_link    TEXT,
  local_asset_id   TEXT REFERENCES reading_room_assets(asset_id) ON DELETE SET NULL,
  state            TEXT NOT NULL CHECK (state IN ('baseline', 'pending_download', 'downloading', 'download_failed', 'indexed', 'removed')),
  first_seen_at    TEXT NOT NULL,
  last_seen_at     TEXT NOT NULL,
  last_synced_at   TEXT,
  last_error       TEXT,
  resource_key     TEXT
);

CREATE INDEX IF NOT EXISTS reading_room_remote_state ON reading_room_remote_files(state, last_seen_at);
CREATE INDEX IF NOT EXISTS reading_room_remote_path ON reading_room_remote_files(relative_path);
CREATE INDEX IF NOT EXISTS reading_room_remote_asset ON reading_room_remote_files(local_asset_id);

CREATE TABLE IF NOT EXISTS reading_names (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  sha256  TEXT NOT NULL CHECK (length(sha256) = 64),
  book_id TEXT NOT NULL,
  PRIMARY KEY (user_id, sha256),
  UNIQUE (user_id, book_id)
);

CREATE INDEX IF NOT EXISTS reading_names_sha256 ON reading_names(sha256);

CREATE TABLE IF NOT EXISTS reading_shelf (
  user_id    INTEGER NOT NULL,
  sha256     TEXT NOT NULL,
  form       TEXT NOT NULL DEFAULT 'book' CHECK (form IN ('book', 'pages')),
  revision   INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  writes     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(writes) AND json_type(writes) = 'object'),
  removed    INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),
  book       TEXT NOT NULL CHECK (json_valid(book) AND json_type(book) = 'object'),
  marks      BLOB,
  marks_tag  TEXT CHECK (marks_tag IS NULL OR length(marks_tag) BETWEEN 1 AND 64),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (user_id, sha256, form),
  FOREIGN KEY (user_id, sha256) REFERENCES reading_names(user_id, sha256) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS enrichment_jobs (
  id                INTEGER PRIMARY KEY,
  item_id           TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  status            TEXT NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'running', 'succeeded', 'needs_review', 'failed', 'cancelled')),
  phase             TEXT NOT NULL DEFAULT 'extract'
                    CHECK (phase IN ('extract', 'enrich')),
  progress          INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  attempts          INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts      INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
  worker_id         TEXT,
  lease_expires_at  TEXT,
  last_heartbeat_at TEXT,
  available_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  last_error_code   TEXT CHECK (last_error_code IS NULL OR last_error_code IN (
                      'extract_empty', 'unsupported_format', 'file_missing',
                      'llm_disabled', 'llm_unavailable', 'llm_timeout',
                      'llm_rate_limited', 'llm_auth', 'schema_invalid',
                      'content_filtered', 'timeout', 'no_text_layer',
                      'model_output_invalid'
                    )),
  last_error_text   TEXT,
  model             TEXT,
  prompt_version    TEXT,
  input_chars       INTEGER CHECK (input_chars IS NULL OR input_chars >= 0),
  input_tokens      INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
  output_tokens     INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  started_at        TEXT,
  finished_at       TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS enrichment_one_active_per_item
  ON enrichment_jobs(item_id) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS enrichment_claim
  ON enrichment_jobs(status, available_at, lease_expires_at);
CREATE INDEX IF NOT EXISTS enrichment_item_history
  ON enrichment_jobs(item_id, created_at DESC);

CREATE TABLE IF NOT EXISTS ocr_jobs (
  item_id      TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  status       TEXT NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued', 'running', 'done', 'failed')),
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  text         TEXT NOT NULL DEFAULT '',
  last_error   TEXT,
  created_at   TEXT NOT NULL,
  started_at   TEXT,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS ocr_jobs_claim ON ocr_jobs(status, available_at);

CREATE TABLE IF NOT EXISTS reading_room_scans (
  item_id     TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  status      TEXT NOT NULL DEFAULT 'queued'
              CHECK (status IN ('queued', 'done', 'has_text', 'unsure', 'skipped', 'failed')),
  attempts    INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  is_scan     INTEGER CHECK (is_scan IN (0, 1)),
  text        TEXT NOT NULL DEFAULT '',
  last_error  TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS reading_room_scans_status ON reading_room_scans(status, attempts);

CREATE TABLE IF NOT EXISTS page_cuts (
  sha256       TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued', 'running', 'cut', 'whole', 'failed')),
  made         TEXT CHECK (made IS NULL OR length(made) = 64),
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS page_cuts_claim ON page_cuts(status, available_at);
CREATE INDEX IF NOT EXISTS page_cuts_made ON page_cuts(made);

CREATE TABLE IF NOT EXISTS box_sets (
  sha256       TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued', 'running', 'cut', 'whole', 'failed')),
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS box_sets_claim ON box_sets(status, available_at);

CREATE TABLE IF NOT EXISTS remarkable_documents (
  id           TEXT PRIMARY KEY,
  status       TEXT NOT NULL
               CHECK (status IN ('known', 'waiting', 'scan', 'added', 'taken', 'double', 'left_out', 'gone')),
  is_chosen    INTEGER NOT NULL DEFAULT 0 CHECK (is_chosen IN (0, 1)),
  item_id      TEXT,
  text         TEXT NOT NULL DEFAULT '',
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS remarkable_documents_next ON remarkable_documents(status, available_at);
CREATE INDEX IF NOT EXISTS remarkable_documents_item ON remarkable_documents(item_id);

CREATE TABLE IF NOT EXISTS paper_shares (
  revision  TEXT PRIMARY KEY CHECK (length(revision) = 36),
  owner_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  digest    TEXT NOT NULL CHECK (length(digest) = 64),
  page      INTEGER NOT NULL CHECK (page > 0),
  shared_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS front_texts (
  item_id      TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  sha256       TEXT NOT NULL CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
  text         TEXT NOT NULL DEFAULT '',
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (item_id, sha256)
);

CREATE INDEX IF NOT EXISTS front_texts_next ON front_texts(status, available_at);

CREATE TABLE IF NOT EXISTS full_texts (
  sha256       TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued', 'scan', 'read', 'has_text', 'done', 'failed')),
  pages        INTEGER NOT NULL DEFAULT 0 CHECK (pages >= 0),
  wanted       INTEGER NOT NULL DEFAULT 0 CHECK (wanted >= 0),
  answered     INTEGER NOT NULL DEFAULT 0 CHECK (answered >= 0),
  made         TEXT CHECK (made IS NULL OR length(made) = 64),
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT,
  rule         INTEGER NOT NULL DEFAULT 0 CHECK (rule >= 0)
);

CREATE INDEX IF NOT EXISTS full_texts_next ON full_texts(status, available_at);
CREATE INDEX IF NOT EXISTS full_texts_made ON full_texts(made);

CREATE TABLE IF NOT EXISTS cover_searches (
  item_id      TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  status       TEXT NOT NULL CHECK (status IN ('queued', 'unread', 'read', 'found', 'none')),
  asked        TEXT NOT NULL,
  is_agreed    INTEGER NOT NULL DEFAULT 0 CHECK (is_agreed IN (0, 1)),
  is_named     INTEGER NOT NULL DEFAULT 0 CHECK (is_named IN (0, 1)),
  source       TEXT,
  said         TEXT,
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS cover_searches_next ON cover_searches(status, available_at);

CREATE TABLE IF NOT EXISTS text_marks (
  sha256       TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
  words        INTEGER NOT NULL DEFAULT 0 CHECK (words >= 0),
  pages        INTEGER NOT NULL DEFAULT 0 CHECK (pages >= 0),
  reason       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS text_marks_next ON text_marks(status, available_at);

CREATE TABLE IF NOT EXISTS original_pages (
  sha256        TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  task          TEXT NOT NULL DEFAULT 'look' CHECK (task IN ('look', 'print')),
  status        TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'done', 'failed')),
  needed        INTEGER CHECK (needed IN (0, 1)),
  reason        TEXT,
  asked         INTEGER NOT NULL DEFAULT 0 CHECK (asked IN (0, 1)),
  wanted_at     TEXT,
  wanted_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
  attempts      INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at  TEXT NOT NULL,
  share         REAL NOT NULL DEFAULT 0 CHECK (share BETWEEN 0 AND 1),
  page_count    INTEGER CHECK (page_count IS NULL OR page_count > 0),
  size_bytes    INTEGER CHECK (size_bytes IS NULL OR size_bytes > 0),
  right_to_left INTEGER NOT NULL DEFAULT 0 CHECK (right_to_left IN (0, 1)),
  last_error    TEXT,
  created_at    TEXT NOT NULL,
  finished_at   TEXT
);

CREATE INDEX IF NOT EXISTS original_pages_claim ON original_pages(status, available_at);

CREATE TABLE IF NOT EXISTS covers (
  sha256       TEXT PRIMARY KEY CHECK (length(sha256) = 64),
  status       TEXT NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued', 'running', 'made', 'none', 'failed')),
  reason       TEXT,
  width        INTEGER CHECK (width IS NULL OR width > 0),
  height       INTEGER CHECK (height IS NULL OR height > 0),
  tint         TEXT CHECK (tint IS NULL OR length(tint) = 6),
  recipe       INTEGER NOT NULL DEFAULT 0,
  hidden       INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
  attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  finished_at  TEXT,
  CHECK (status <> 'made' OR width IS NOT NULL AND height IS NOT NULL AND tint IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS covers_claim ON covers(status, available_at);

CREATE TABLE IF NOT EXISTS jackets (
  key      TEXT PRIMARY KEY CHECK (length(key) = 64),
  width    INTEGER CHECK (width IS NULL OR width > 0),
  height   INTEGER CHECK (height IS NULL OR height > 0),
  tint     TEXT CHECK (tint IS NULL OR length(tint) = 6),
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  tried_at INTEGER NOT NULL,
  error    TEXT,
  CHECK (width IS NULL OR height IS NOT NULL AND tint IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS arrivals (
  id         TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  found      TEXT NOT NULL,
  result     TEXT NOT NULL CHECK (json_valid(result) AND json_type(result) = 'object'),
  details    TEXT NOT NULL CHECK (json_valid(details) AND json_extract(details, '$.kind') IN ('book', 'journal')),
  state      TEXT NOT NULL CHECK (state IN ('offered', 'coming', 'ready', 'failed')),
  error      TEXT CHECK (error IS NULL OR error IN (
               'no_downloads_left', 'not_found', 'no_space', 'too_large',
               'unreadable', 'off', 'interrupted', 'unavailable'
             )),
  job_id     TEXT,
  tries      INTEGER NOT NULL DEFAULT 0 CHECK (tries >= 0),
  spent      INTEGER NOT NULL DEFAULT 0 CHECK (spent IN (0, 1)),
  sent_at    REAL,
  item_id    TEXT REFERENCES items(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  changed_at TEXT,
  UNIQUE (user_id, found),
  CHECK (state <> 'ready' OR item_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS arrivals_state ON arrivals(state, changed_at);
CREATE INDEX IF NOT EXISTS arrivals_found ON arrivals(found);
CREATE INDEX IF NOT EXISTS arrivals_item ON arrivals(item_id);

CREATE TABLE IF NOT EXISTS member_jobs (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id  TEXT NOT NULL,
  hidden  INTEGER NOT NULL CHECK (hidden IN (0, 1)),
  started INTEGER NOT NULL CHECK (started IN (0, 1)),
  PRIMARY KEY (user_id, job_id)
);

CREATE INDEX IF NOT EXISTS member_jobs_job ON member_jobs(job_id);

CREATE TABLE IF NOT EXISTS enrichment_suggestions (
  item_id        TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  job_id         INTEGER REFERENCES enrichment_jobs(id) ON DELETE SET NULL,
  payload        TEXT NOT NULL CHECK (json_valid(payload) AND json_type(payload) = 'object'),
  confidence     TEXT NOT NULL DEFAULT '{}'
                 CHECK (json_valid(confidence) AND json_type(confidence) = 'object'),
  source         TEXT NOT NULL CHECK (source IN ('model', 'local')),
  model          TEXT,
  prompt_version TEXT,
  accepted_fields TEXT NOT NULL DEFAULT '[]'
                 CHECK (json_valid(accepted_fields) AND json_type(accepted_fields) = 'array'),
  generated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  accepted_at    TEXT
);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
  worker_id      TEXT PRIMARY KEY,
  version        TEXT NOT NULL,
  model_label    TEXT NOT NULL,
  last_seen      TEXT NOT NULL,
  state          TEXT NOT NULL CHECK (state IN ('starting', 'idle', 'running', 'stopping', 'error', 'offline')),
  current_job_id INTEGER REFERENCES enrichment_jobs(id) ON DELETE SET NULL,
  updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS worker_heartbeats_seen ON worker_heartbeats(last_seen DESC);
CREATE INDEX IF NOT EXISTS worker_heartbeats_state ON worker_heartbeats(state);

CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY CHECK (key IN (
             'upload_max_bytes', 'user_quota_bytes', 'cover_max_bytes',
             'invite_ttl_hours', 'reset_ttl_minutes', 'delete_grace_days',
             'reject_cooldown_days', 'registration_open', 'email_verification',
             'mail_transport', 'llm_enabled', 'worker_concurrency'
           )),
  value      TEXT NOT NULL CHECK (json_valid(value)),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO settings(key, value) VALUES
  ('upload_max_bytes',      '1073741824'),
  ('user_quota_bytes',      '21474836480'),
  ('cover_max_bytes',       '52428800'),
  ('invite_ttl_hours',      '168'),
  ('reset_ttl_minutes',     '60'),
  ('delete_grace_days',     '7'),
  ('reject_cooldown_days',  '30'),
  ('registration_open',     'true'),
  ('email_verification',    'true'),
  ('mail_transport',        '"console"'),
  ('llm_enabled',           'true'),
  ('worker_concurrency',    '1');

CREATE TABLE IF NOT EXISTS email_outbox (
  id                   INTEGER PRIMARY KEY,
  idempotency_key      TEXT NOT NULL UNIQUE,
  template             TEXT NOT NULL CHECK (template IN (
                         'waitlist_received', 'email_verification',
                         'waitlist_approved', 'waitlist_rejected',
                         'password_reset', 'welcome', 'admin_new_request',
                         'email_change'
                       )),
  recipient            TEXT NOT NULL COLLATE NOCASE,
  vars_json            TEXT NOT NULL DEFAULT '{}'
                       CHECK (json_valid(vars_json) AND json_type(vars_json) = 'object'),
  status               TEXT NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'sending', 'sent', 'failed', 'cancelled')),
  attempts             INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts         INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
  provider_message_id  TEXT,
  last_error           TEXT CHECK (last_error IS NULL OR last_error IN (
                         'recipient_rejected', 'provider_unavailable',
                         'rate_limited', 'timeout', 'invalid_request', 'cancelled'
                       )),
  created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  sent_at              TEXT,
  next_attempt_at      TEXT,
  lease_expires_at     TEXT,
  claimed_by           TEXT,
  invitation_id        INTEGER REFERENCES invitations(id) ON DELETE SET NULL,
  password_reset_id    INTEGER REFERENCES password_reset_tokens(id) ON DELETE SET NULL,
  email_change_id      INTEGER REFERENCES email_change_requests(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS email_outbox_claim
  ON email_outbox(status, next_attempt_at, lease_expires_at);
CREATE INDEX IF NOT EXISTS email_outbox_created
  ON email_outbox(created_at DESC);
CREATE INDEX IF NOT EXISTS email_outbox_template_status
  ON email_outbox(template, status);

CREATE TABLE IF NOT EXISTS invitation_sends (
  id                   INTEGER PRIMARY KEY,
  invitation_id        INTEGER NOT NULL REFERENCES invitations(id) ON DELETE CASCADE,
  outbox_id            INTEGER REFERENCES email_outbox(id) ON DELETE SET NULL,
  attempt_number       INTEGER NOT NULL CHECK (attempt_number >= 1),
  status               TEXT NOT NULL CHECK (status IN ('queued', 'sending', 'sent', 'failed', 'cancelled')),
  provider_message_id  TEXT,
  last_error           TEXT CHECK (last_error IS NULL OR last_error IN (
                         'recipient_rejected', 'provider_unavailable',
                         'rate_limited', 'timeout', 'invalid_request', 'cancelled'
                       )),
  created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  sent_at              TEXT
);

CREATE INDEX IF NOT EXISTS invitation_sends_history
  ON invitation_sends(invitation_id, created_at DESC);

CREATE TABLE IF NOT EXISTS audit_log (
  id             INTEGER PRIMARY KEY,
  actor_user_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action         TEXT NOT NULL CHECK (action IN (
                   'waitlist.submit', 'waitlist.verify', 'waitlist.approve',
                   'waitlist.reject', 'waitlist.reopen',
                   'invitation.create', 'invitation.resend', 'invitation.revoke',
                   'invitation.use', 'registration.complete',
                   'session.login', 'session.logout', 'password.change',
                   'password.reset.request', 'password.reset.complete',
                   'profile.update', 'email.change.request',
                   'email.change.verify', 'email.change.apply',
                   'item.upload', 'item.update', 'item.publish',
                   'item.unpublish', 'item.delete', 'item.restore',
                   'item.suggestion.accept', 'worker.retry',
                   'user.bootstrap_admin', 'user.suspend', 'user.reactivate', 'user.grant_admin',
                   'user.revoke_admin', 'user.send_reset',
                   'item.moderate.unpublish', 'item.moderate.restore_public',
                   'item.moderate.remove', 'settings.update',
                   'outbox.retry', 'outbox.cancel', 'database.backup',
                   'database.write',
                   'live.fetch.request', 'live.fetch.ready', 'live.fetch.failed',
                   'live.settings.update', 'live.cache.clear',
                   'order.added', 'order.ready', 'order.failed', 'order.cancelled'
                 )),
  target_type    TEXT,
  target_id      TEXT,
  detail_json    TEXT NOT NULL DEFAULT '{}'
                 CHECK (json_valid(detail_json) AND json_type(detail_json) = 'object'),
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS audit_created ON audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS audit_actor ON audit_log(actor_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_target ON audit_log(target_type, target_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_action ON audit_log(action, created_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
  title,
  subtitle,
  authors,
  journal_name,
  abstract,
  keywords,
  subjects,
  description,
  content = 'items',
  content_rowid = 'rowid',
  tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS items_fts_after_insert AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description)
  VALUES (new.rowid, new.title, new.subtitle, new.authors, new.journal_name, new.abstract, new.keywords, new.subjects, new.description);
END;

CREATE TRIGGER IF NOT EXISTS items_fts_after_delete AFTER DELETE ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description)
  VALUES ('delete', old.rowid, old.title, old.subtitle, old.authors, old.journal_name, old.abstract, old.keywords, old.subjects, old.description);
END;

CREATE TRIGGER IF NOT EXISTS items_fts_after_update AFTER UPDATE OF title, subtitle, authors, journal_name, abstract, keywords, subjects, description ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description)
  VALUES ('delete', old.rowid, old.title, old.subtitle, old.authors, old.journal_name, old.abstract, old.keywords, old.subjects, old.description);
  INSERT INTO items_fts(rowid, title, subtitle, authors, journal_name, abstract, keywords, subjects, description)
  VALUES (new.rowid, new.title, new.subtitle, new.authors, new.journal_name, new.abstract, new.keywords, new.subjects, new.description);
END;

CREATE TRIGGER IF NOT EXISTS users_touch_updated_at AFTER UPDATE ON users
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE users SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS waitlist_touch_updated_at AFTER UPDATE ON waitlist_requests
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE waitlist_requests SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS email_change_touch_updated_at AFTER UPDATE ON email_change_requests
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE email_change_requests SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS items_touch_updated_at AFTER UPDATE ON items
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE items SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS reading_goes_with_the_last_item BEFORE DELETE ON items BEGIN
  DELETE FROM reading_names
  WHERE sha256 = (SELECT sha256 FROM item_files WHERE item_id = OLD.id) AND NOT EXISTS (
    SELECT 1 FROM item_files f JOIN items i ON i.id = f.item_id
    WHERE f.sha256 = reading_names.sha256 AND i.id <> OLD.id AND (
      i.owner_id = reading_names.user_id OR i.visibility = 'public'
      OR i.id = reading_names.book_id AND OLD.owner_id <> reading_names.user_id
    )
  );
END;

CREATE TRIGGER IF NOT EXISTS reading_follows_a_new_file AFTER UPDATE OF sha256 ON item_files
WHEN NEW.sha256 <> OLD.sha256
BEGIN
  UPDATE OR IGNORE reading_names SET sha256 = NEW.sha256
  WHERE sha256 = OLD.sha256 AND NOT EXISTS (
    SELECT 1 FROM item_files f JOIN items i ON i.id = f.item_id
    WHERE f.sha256 = OLD.sha256 AND (i.owner_id = reading_names.user_id OR i.visibility = 'public' OR i.id = reading_names.book_id)
  ) AND EXISTS (
    SELECT 1 FROM items i
    WHERE i.id = NEW.item_id AND (i.owner_id = reading_names.user_id OR i.visibility = 'public' OR i.id = reading_names.book_id)
  );
  UPDATE reading_names
  SET book_id = lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6)))
  WHERE sha256 = OLD.sha256 AND book_id = NEW.item_id;
END;

CREATE TABLE IF NOT EXISTS tablet_keys (
  id           TEXT PRIMARY KEY,
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name         TEXT NOT NULL,
  key_hash     TEXT NOT NULL UNIQUE,
  created_at   TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at   TEXT,
  can_send     INTEGER NOT NULL DEFAULT 0 CHECK (can_send IN (0, 1))
);

CREATE TABLE IF NOT EXISTS agent_keys (
  id              TEXT PRIMARY KEY,
  user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name            TEXT NOT NULL,
  key_hash        TEXT NOT NULL UNIQUE,
  client          TEXT,
  may_look_beyond INTEGER NOT NULL DEFAULT 0 CHECK (may_look_beyond IN (0, 1)),
  may_order       INTEGER NOT NULL DEFAULT 0 CHECK (may_order IN (0, 1)),
  created_at      TEXT NOT NULL,
  last_used_at    TEXT,
  revoked_at      TEXT
);

CREATE INDEX IF NOT EXISTS agent_keys_user ON agent_keys(user_id);

CREATE TABLE IF NOT EXISTS orders (
  id         TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  agent_id   TEXT REFERENCES agent_keys(id) ON DELETE SET NULL,
  work_id    TEXT NOT NULL,
  work       TEXT NOT NULL CHECK (json_valid(work) AND json_type(work) = 'object'),
  question   TEXT NOT NULL DEFAULT '',
  state      TEXT NOT NULL CHECK (state IN ('coming', 'ready', 'failed')),
  reason     TEXT,
  ways       TEXT NOT NULL CHECK (json_valid(ways) AND json_type(ways) = 'array'),
  later      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(later) AND json_type(later) = 'array'),
  way        TEXT CHECK (way IS NULL OR json_valid(way)),
  tried      INTEGER NOT NULL DEFAULT 0,
  not_before REAL,
  arrival_id TEXT,
  item_id    TEXT REFERENCES items(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL,
  changed_at TEXT NOT NULL,
  UNIQUE (user_id, work_id)
);

CREATE INDEX IF NOT EXISTS orders_state ON orders(state, created_at);

CREATE TABLE IF NOT EXISTS way_results (
  way      TEXT NOT NULL,
  place    TEXT NOT NULL,
  tried_at TEXT NOT NULL,
  seconds  REAL,
  bytes    INTEGER,
  seeds    INTEGER,
  result   TEXT NOT NULL,
  PRIMARY KEY (way, place, tried_at)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS found_works (
  user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  id       TEXT NOT NULL,
  work     TEXT NOT NULL CHECK (json_valid(work) AND json_type(work) = 'object'),
  found_at TEXT NOT NULL,
  PRIMARY KEY (user_id, id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS answers (
  id         TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  agent_id   TEXT REFERENCES agent_keys(id) ON DELETE SET NULL,
  question   TEXT NOT NULL,
  finds      TEXT NOT NULL CHECK (json_valid(finds) AND json_type(finds) = 'array'),
  created_at TEXT NOT NULL,
  seen_at    TEXT
);

CREATE INDEX IF NOT EXISTS answers_user ON answers(user_id, created_at);

CREATE TABLE IF NOT EXISTS topics (
  user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name     TEXT NOT NULL,
  asked    TEXT NOT NULL CHECK (json_valid(asked) AND json_type(asked) = 'object'),
  shown    TEXT NOT NULL CHECK (json_valid(shown) AND json_type(shown) = 'array'),
  asked_at TEXT NOT NULL,
  PRIMARY KEY (user_id, name)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS suggestions (
  id         TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('gap', 'footnotes')),
  works      TEXT NOT NULL CHECK (json_valid(works) AND json_type(works) = 'array'),
  made_at    TEXT NOT NULL,
  removed_at TEXT
);

CREATE INDEX IF NOT EXISTS suggestions_user ON suggestions(user_id, made_at);

CREATE TABLE IF NOT EXISTS measures (
  month   TEXT PRIMARY KEY CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'),
  made_at TEXT NOT NULL,
  topics  TEXT NOT NULL CHECK (json_valid(topics) AND json_type(topics) = 'array')
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS traffic (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  state         TEXT NOT NULL CHECK (state IN ('quiet', 'normal', 'busy', 'protect')),
  reason        TEXT NOT NULL,
  amount        REAL,
  since         INTEGER NOT NULL,
  seen_at       INTEGER NOT NULL,
  controls_from INTEGER NOT NULL,
  free_until    INTEGER NOT NULL DEFAULT 0,
  waits         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(waits) AND json_type(waits) = 'object')
);

CREATE TABLE IF NOT EXISTS traffic_hours (
  hour    TEXT PRIMARY KEY,
  members INTEGER NOT NULL DEFAULT 0,
  quiet   INTEGER NOT NULL DEFAULT 0,
  normal  INTEGER NOT NULL DEFAULT 0,
  busy    INTEGER NOT NULL DEFAULT 0,
  protect INTEGER NOT NULL DEFAULT 0,
  begun   INTEGER NOT NULL DEFAULT 0,
  waited  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS presence (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  seen_at INTEGER NOT NULL,
  sha256  TEXT
);

CREATE TABLE IF NOT EXISTS wanted_books (
  sha256 TEXT PRIMARY KEY,
  rank   INTEGER NOT NULL
);

CREATE TRIGGER IF NOT EXISTS file_sums_go_with_the_last_file AFTER DELETE ON item_files
WHEN NOT EXISTS (SELECT 1 FROM item_files WHERE sha256 = OLD.sha256)
BEGIN
  DELETE FROM file_sums WHERE sha256 = OLD.sha256;
END;

CREATE TRIGGER IF NOT EXISTS file_has_a_new_edition AFTER UPDATE OF sha256 ON item_files
WHEN NEW.sha256 <> OLD.sha256
BEGIN
  INSERT OR IGNORE INTO file_editions(sha256, next) VALUES (OLD.sha256, NEW.sha256);
END;

CREATE TRIGGER IF NOT EXISTS reading_name_of_an_item_that_returns AFTER INSERT ON item_files BEGIN
  UPDATE reading_names
  SET book_id = lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6)))
  WHERE book_id = NEW.item_id AND sha256 <> NEW.sha256;
END;

CREATE TRIGGER IF NOT EXISTS email_outbox_touch_updated_at AFTER UPDATE ON email_outbox
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE email_outbox SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS worker_heartbeat_touch_updated_at AFTER UPDATE ON worker_heartbeats
WHEN NEW.updated_at = OLD.updated_at
BEGIN
  UPDATE worker_heartbeats SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE worker_id = NEW.worker_id;
END;
