-- Additional schema for author/admin portal.
-- Run this once on the same database used by om.

ALTER TABLE articles ADD COLUMN IF NOT EXISTS structure_score INTEGER DEFAULT 0 NOT NULL;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS clarity_score INTEGER DEFAULT 0 NOT NULL;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS conciseness_score INTEGER DEFAULT 0 NOT NULL;

CREATE TABLE IF NOT EXISTS portal_users (
    id              SERIAL PRIMARY KEY,
    email           VARCHAR(255) UNIQUE NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    role            VARCHAR(20) NOT NULL CHECK (role IN ('admin', 'author')),
    author_id       INTEGER REFERENCES authors(id) ON DELETE SET NULL,
    is_active       BOOLEAN DEFAULT TRUE NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS signup_invite_codes (
    id                  SERIAL PRIMARY KEY,
    code                VARCHAR(80) UNIQUE NOT NULL,
    created_by_user_id  INTEGER REFERENCES portal_users(id) ON DELETE SET NULL,
    used_by_user_id     INTEGER REFERENCES portal_users(id) ON DELETE SET NULL,
    is_active           BOOLEAN DEFAULT TRUE NOT NULL,
    expires_at          TIMESTAMPTZ,
    used_at             TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_signup_invite_codes_code ON signup_invite_codes(code);
CREATE INDEX IF NOT EXISTS idx_signup_invite_codes_active ON signup_invite_codes(is_active);
