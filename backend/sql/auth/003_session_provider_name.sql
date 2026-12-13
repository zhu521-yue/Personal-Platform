-- 旧会话和本地账号不需要回填，保留已有昵称与登录状态。
ALTER TABLE auth.user_sessions ADD COLUMN IF NOT EXISTS provider_name varchar(100);
COMMENT ON COLUMN auth.user_sessions.provider_name IS '本次第三方授权返回的显示名称，本地登录为空';
