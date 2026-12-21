"""Local mail connector for The Library of Babel.

Claims queued email_outbox rows and delivers them through the configured transport:
  console/file : writes a preview file under data/mail-preview and marks sent (also done inline by server)
  cloudflare   : POSTs rendered mail to the Cloudflare Email Worker endpoint in BABEL_MAIL_CONNECTOR_URL
                 with bearer BABEL_MAIL_CONNECTOR_TOKEN. Secrets come from env only.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone

import httpx

import server

WORKER = f"mail-{uuid.uuid4().hex[:8]}"


def claim(conn):
    now = server.now_iso()
    conn.execute("BEGIN IMMEDIATE")
    # Requeue expired sending leases.
    conn.execute("UPDATE email_outbox SET status='queued', lease_expires_at=NULL, claimed_by=NULL, updated_at=? WHERE status='sending' AND lease_expires_at IS NOT NULL AND lease_expires_at<?", (now, now))
    row = conn.execute("SELECT * FROM email_outbox WHERE status='queued' AND (next_attempt_at IS NULL OR next_attempt_at<=?) ORDER BY id LIMIT 1", (now,)).fetchone()
    if not row:
        conn.commit(); return None
    conn.execute("UPDATE email_outbox SET status='sending', claimed_by=?, lease_expires_at=?, attempts=attempts+1, updated_at=? WHERE id=?", (WORKER, server.iso_after(seconds=120), now, row["id"]))
    conn.commit()
    return conn.execute("SELECT * FROM email_outbox WHERE id=?", (row["id"],)).fetchone()


def deliver(row) -> tuple[bool, str | None, str | None]:
    transport = os.environ.get("BABEL_MAIL_TRANSPORT") or server.setting(server.db(), "mail_transport", "console")
    vars_ = json.loads(row["vars_json"] or "{}")
    subject, body = server.render_mail(row["template"], row["recipient"], vars_)
    if transport in ("console", "file"):
        safe_t = re.sub(r"[^a-z0-9_]+", "_", row["template"])
        p = server.MAIL_PREVIEW / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{row['id']}-{safe_t}.txt"
        p.write_text(f"To: {row['recipient']}\nFrom: {server.MAIL_FROM}\nReply-To: {server.MAIL_REPLY_TO}\nSubject: {subject}\n\n{body}", encoding="utf-8")
        return True, f"local-preview-{row['id']}", None
    if transport == "cloudflare":
        url = os.environ.get("BABEL_MAIL_CONNECTOR_URL", "").strip()
        token = os.environ.get("BABEL_MAIL_CONNECTOR_TOKEN", "").strip()
        if not url or not token or token.startswith("<"):
            return False, None, "provider_unavailable"
        try:
            with httpx.Client(timeout=30) as client:
                r = client.post(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json={"to": row["recipient"], "subject": subject, "text": body, "idempotencyKey": row["idempotency_key"]})
            if 200 <= r.status_code < 300:
                try: pid = r.json().get("providerMessageId") or f"cf-{row['id']}"
                except Exception: pid = f"cf-{row['id']}"
                return True, pid, None
            if r.status_code == 429: return False, None, "rate_limited"
            if r.status_code in (400, 422): return False, None, "recipient_rejected" if r.status_code == 422 else "invalid_request"
            return False, None, "provider_unavailable"
        except httpx.TimeoutException:
            return False, None, "timeout"
        except Exception:
            return False, None, "provider_unavailable"
    return False, None, "provider_unavailable"


def main():
    from logsetup import setup as setup_logs  # rotating logs/mail.log
    setup_logs("mail")
    server.load_env_file(); server.init_db()
    conn = server.db()
    print(f"mail connector {WORKER} ready; transport={os.environ.get('BABEL_MAIL_TRANSPORT') or server.setting(conn, 'mail_transport', 'console')}", flush=True)
    while True:
        try:
            row = claim(conn)
            if not row:
                time.sleep(1.0); continue
            ok, pid, err = deliver(row)
            now = server.now_iso()
            if ok:
                conn.execute("UPDATE email_outbox SET status='sent', provider_message_id=?, sent_at=?, last_error=NULL, lease_expires_at=NULL, claimed_by=NULL, updated_at=?, vars_json='{}' WHERE id=?", (pid, now, now, row["id"]))
                conn.execute("UPDATE invitation_sends SET status='sent', provider_message_id=?, sent_at=? WHERE outbox_id=?", (pid, now, row["id"]))
            else:
                attempts = row["attempts"] or 0
                max_attempts = row["max_attempts"] or 5
                if attempts >= max_attempts:
                    conn.execute("UPDATE email_outbox SET status='failed', last_error=?, lease_expires_at=NULL, claimed_by=NULL, updated_at=? WHERE id=?", (err, now, row["id"]))
                    conn.execute("UPDATE invitation_sends SET status='failed', last_error=? WHERE outbox_id=?", (err, row["id"]))
                else:
                    delay = min(7200, 30 * (4 ** max(0, attempts - 1)))
                    conn.execute("UPDATE email_outbox SET status='queued', last_error=?, next_attempt_at=?, lease_expires_at=NULL, claimed_by=NULL, updated_at=? WHERE id=?", (err, server.iso_after(seconds=delay), now, row["id"]))
            conn.commit()
        except KeyboardInterrupt:
            break
        except Exception:
            import traceback; traceback.print_exc()
            try: conn.rollback()
            except Exception: pass
            time.sleep(1.0)


if __name__ == "__main__":
    main()
