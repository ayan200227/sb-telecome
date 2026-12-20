# Schema change: account lockout, encrypted MFA seeds, recovery codes, password reset

Preferred: `cd backend && DATABASE_URL=... alembic upgrade head` (revisions `0001_baseline` and `0002_mfa_lockout_reset`).

Manual fallback, if you cannot use Alembic. Take a backup first, then run once:

## PostgreSQL

```sql
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMP WITH TIME ZONE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_secret VARCHAR(255);
ALTER TABLE users ALTER COLUMN mfa_secret TYPE VARCHAR(255);
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_last_counter BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_recovery_hashes TEXT;
CREATE TABLE IF NOT EXISTS password_reset_tokens (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash VARCHAR(64) NOT NULL UNIQUE,
  expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
  used_at TIMESTAMP WITH TIME ZONE,
  created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_id ON password_reset_tokens (user_id);
```

## SQLite (development only)

Run each statement once; SQLite has no `IF NOT EXISTS` for `ADD COLUMN`. Use the same table definition as above with
`INTEGER PRIMARY KEY` and `DATETIME`, and `mfa_enabled BOOLEAN NOT NULL DEFAULT 0`. Development databases can simply be recreated.

## Notes

- Earlier builds stored TOTP seeds as plain text. This change encrypts new seeds. Users who enrolled in an earlier build
  must reset MFA with `app.account_recovery --reset-mfa` and enrol again. Nothing had been deployed to production before this.
