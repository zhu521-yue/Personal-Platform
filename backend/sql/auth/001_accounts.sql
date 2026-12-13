-- Bootstrap only. Run inside a transaction. Do not replace existing data.
CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nickname varchar(100) NOT NULL,
    avatar text,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    register_source text NOT NULL DEFAULT 'local'
        CHECK (register_source IN ('local', 'wechat', 'feishu')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz
);

CREATE TABLE IF NOT EXISTS auth.user_passwords (
    user_id bigint PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    username varchar(32) NOT NULL CONSTRAINT uq_local_username UNIQUE
        CHECK (username ~ '^[a-z0-9_]{4,32}$'),
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS auth.user_sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    login_type text NOT NULL DEFAULT 'local' CHECK (login_type IN ('local', 'wechat', 'feishu')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_session_user ON auth.user_sessions(user_id);
CREATE INDEX IF NOT EXISTS ix_session_expiry ON auth.user_sessions(expires_at);

CREATE TABLE IF NOT EXISTS auth.refresh_tokens (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id bigint NOT NULL REFERENCES auth.user_sessions(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_refresh_session ON auth.refresh_tokens(session_id);
CREATE INDEX IF NOT EXISTS ix_refresh_expiry ON auth.refresh_tokens(expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_current
    ON auth.refresh_tokens(session_id) WHERE used_at IS NULL;
