CREATE TABLE IF NOT EXISTS auth.user_identities (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('feishu', 'wechat')),
    app_id text NOT NULL,
    open_id text NOT NULL,
    tenant_key text,
    union_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_identity UNIQUE (provider, app_id, open_id)
);
CREATE INDEX IF NOT EXISTS ix_identity_user ON auth.user_identities(user_id);

-- 仅保留验证回调所需的摘要。授权码、飞书令牌和浏览器中的原始随机值不入库。
CREATE TABLE IF NOT EXISTS auth.oauth_attempts (
    state_hash text PRIMARY KEY,
    provider text NOT NULL CHECK (provider IN ('feishu', 'wechat')),
    app_id text NOT NULL,
    browser_hash text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_attempt_expiry ON auth.oauth_attempts(expires_at);
