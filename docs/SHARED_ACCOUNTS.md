# Shared accounts and Library access

A shared identity can sign in without Library membership. Account creation uses the same users and password policy as an invitation. It does not issue a session. The public endpoints require the normal CSRF cookie and header.

- `POST /api/v2/auth/account/start`: `email`, `purpose` (`register` or `recover`) and `turnstile_token`. The response is 202 whether or not the address qualifies. The provider sends an eight-digit code for ten minutes. Five tries per code, one send per minute and five per hour per address.
- `POST /api/v2/auth/account/finish`: same address and purpose, `code`, `password` and, for registration, `username`. Sign in separately. Recovery ends provider sessions and outstanding resets. It cannot close independent sessions of client products.
- `POST /api/v2/auth/apply`: authenticated session and optional `note`. The server takes the verified address from the account. A valid prior approval for that address is honoured. Other requests go to the existing review queue. Approve, reject, reopen or revoke linked requests without issuing another registration link.

Existing accounts and accounts created by invitation retain Library access. Shared accounts require an explicit `granted` row for `library` in `product_access`. A missing row denies access. Check access on each request, including file downloads, reader, legacy routes and sync. A restricted session sees visitor data and its `libraryAccess`, not the catalogue. Other products must not infer membership from a successful login.

## Release order

Before accepting registrations, ensure all processes that serve users enforce membership. Update the mail connector and provider together, before the client. Confirm the Cloudflare mail connector has a neutral sender and reply address, Turnstile is configured, and registration is open. Set `BABEL_SHARED_ACCOUNTS=1` on the provider only after these checks. Without this switch, remote registration and recovery fail closed. The local preview redacts codes. Tests capture the delivery boundary with made-up accounts. Do not roll back to a server which assumes all active accounts are members after creating a shared account. Close registration first and retain the membership gate.
