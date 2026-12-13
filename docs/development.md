# 锋锋工作台 · 登录与认证开发设计

**本次范围**　桌面 Chrome 通过 FastAPI 网关访问本机的账号注册、密码登录、飞书授权、当前身份、凭证续期和退出接口。认证服务以 PostgreSQL 持久化本站用户、登录身份及设备会话，网关与认证服务分别运行。启动和测试见[开发步骤](implementation.md)，静态预览、表单和跳转见[前端设计](frontend.md)。

**产品规则**　本地账号开放注册。飞书登录受应用可用范围限制，首次成功授权会创建独立的本站账号，暂不支持绑定已有账号。工作台首页包含左侧导航和四个领域面板，点击左下角的登录名称可查看完整名称并退出。其余入口暂未开放，领域面板尚未接入实时数据。后续业务数据归属统一使用本站用户 ID。

## 1. 服务边界

```text
浏览器  http://localhost:3000
   │   请求 /api/* 时访问 http://localhost:8000
   ▼
FastAPI 网关 :8000 ──► 认证服务 :8001 ──► myagent 库的 auth 模式
                         └─────────────► 飞书开放平台（换取凭证、查询身份）
```

| 位置 | 责任 | 限制 |
| --- | --- | --- |
| 浏览器 | 展示登录页、校验输入、提交请求、根据当前身份跳转 | 脚本不读 JWT，不持久化密码或令牌 |
| [网关](../backend/gateway/) | 按方法与路径路由、处理跨源和来源校验、按来源限流、验证访问 JWT | 读取公钥和内部服务凭证，不查业务表 |
| [认证服务](../backend/services/auth_service/) | 注册、密码登录、飞书授权与身份映射、账号限流、签发和轮换凭证、检查或撤销设备会话 | 签名私钥、飞书应用密钥和数据库连接仅供后端使用，内部请求需验证网关凭证 |
| 后续业务服务 | 论文精读 8002、个人助手 8003、电商 8004、金融 8005、副业 8006、知识库 8007、模型 8008 | 按经验证的用户 ID 检查每项资源的归属。未开发的服务暂不注册路由 |

认证服务按职责分层。[Controller](../backend/services/auth_service/controller/accounts.py) 接收请求、按[模型](../backend/services/auth_service/model/account.py)校验格式、构造响应。[Service](../backend/services/auth_service/service/accounts.py) 调度业务并确定事务边界。[Mapper](../backend/services/auth_service/mapper/accounts.py) 使用 SQLAlchemy ORM 或[参数化 SQL](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html)读写数据。共享的[配置与验签代码](../backend/common/)供网关和认证服务使用。

[初始化程序](../backend/setup_db.py)优先使用 `MYAGENT_DATABASE_URL`。默认以角色 `myagent` 连接 `127.0.0.1:5432` 上的同名数据库，从环境变量或 `docker/.env` 读取 `MYAGENT_PG_PASSWORD`。在本机忽略目录 `.local/` 保存 `private.pem`、`public.pem` 和 `gateway.key`。如已有密钥不配对，应恢复匹配的密钥材料，避免覆盖已有私钥。

## 2. 浏览器接口契约

以下路径相对网关 `http://localhost:8000`。网关只代理允许的方法和路径。密码登录与注册使用 JSON，查询、续期、退出无需请求体。飞书登录与回调使用浏览器顶层导航。204 响应没有正文。合法的 CORS 预检先于身份校验处理。

| 方法与路径 | 身份条件与输入 | 成功响应 |
| --- | --- | --- |
| `POST /api/auth/register` | 公开，`{username,password}` | 201，返回用户并写入两条 Cookie |
| `POST /api/auth/login` | 公开，`{username,password}` | 200，返回用户并写入两条 Cookie |
| `GET /api/auth/feishu/login` | 公开，发起飞书登录 | 302，写入短期 Cookie 并前往飞书授权页 |
| `GET /api/auth/feishu/callback` | 飞书回调，校验 `state`、发起浏览器与授权结果 | 303，写入本站登录 Cookie，返回前端根路径 `/` |
| `GET /api/auth/me` | 有效 JWT，认证服务复查会话与账号状态 | 200，返回用户。缺失、过期或会话已撤销时 401 |
| `POST /api/auth/refresh` | 无请求体，凭刷新 Cookie 续期，允许访问 JWT 已过期 | 204，轮换两条 Cookie |
| `POST /api/auth/logout` | 无请求体，通过刷新凭证或有效访问 JWT 定位当前会话 | 204，撤销会话，清除两条 Cookie。重复退出也返回 204 |

**本地账号输入约束**　密码登录和注册只接受 `username`、`password` 两个字符串。账号去首尾空白，校验 `^[A-Za-z0-9_]{4,32}$`，统一转小写后存储与查询。注册密码 8–128 个字符，登录密码非空，均保留原文空白。确认密码只在前端比对。本地账号的初始昵称为规范化后的账号。

成功示例，适用于注册、密码登录与查询当前用户。

```json
{"user":{"id":10001,"nickname":"本站昵称","login_type":"local","login_name":"demo_01"}}
```

`login_type` 和 `login_name` 对应当前会话。本地登录显示 `user_passwords.username`，飞书登录显示本次授权返回的名称。旧飞书会话没有记录授权名称时使用本站昵称 `nickname`，重新授权即可更新显示。登录名称仅供展示，业务数据归属始终按用户 ID 判断。

错误示例，统一由服务或网关返回安全的提示。

```json
{"code":"INVALID_CREDENTIALS","message":"账号或密码错误。"}
```

| HTTP | 示例错误码 | 处理 |
| --- | --- | --- |
| 401 | `INVALID_CREDENTIALS`、`UNAUTHENTICATED` | 账号不存在与密码错误共用提示。只有受保护请求可以尝试续期 |
| 403 | `ACCOUNT_DISABLED`、`ORIGIN_DENIED` | 账号被禁用，或写请求来源不可信。禁止自动续期 |
| 409 / 422 | `USERNAME_TAKEN` / `INVALID_INPUT` | 账号已用时定位账号框。未指明字段的校验错误显示在表单下方 |
| 413 / 415 | `PAYLOAD_TOO_LARGE` / `INVALID_INPUT` | 网关限制请求体 16 KiB。登录和注册使用 `application/json` |
| 429 / 503 | `TOO_MANY_REQUESTS` / `SERVICE_UNAVAILABLE` | 控制重复尝试或提示服务暂不可用，不当作密码错误 |

## 3. 认证流程

### 账号注册与登录

1. 注册时先计算带随机盐的 [Argon2id 密码哈希](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)。在同一事务内创建用户、账号、设备会话和首个刷新凭证摘要。并发重名由唯一约束兜底，失败整体回滚。
2. 登录时验证密码、检查账号可用性，创建新设备会话并记录最近登录时间。网关按来源 IP 限制注册和登录合计每分钟 60 次。认证服务按账号限制每分钟 10 次失败尝试，包含正在处理的请求，成功后清除该账号的失败计数。单进程内存计数不会跨进程同步。
3. 事务提交成功后才发送登录 Cookie。注册或登录成功后，浏览器跳转至 `/workspace.html`。已有有效会话的用户访问登录页时也会自动进入工作台。
4. 工作台在首次加载和历史恢复时先调用 `/me` 验证身份。确认前不展示用户资料，未登录或续期失效时返回登录页。后续业务接口仍须独立校验身份与资源归属。

### 飞书授权登录

认证服务启动时加载 `.local/feishu.env` 中的应用凭证及回调地址。缺少配置时，飞书入口返回不可用提示，本地账号仍可注册和登录。飞书后台配置及适用范围见[运行和验收](implementation.md#6-飞书登录配置与验收)。

1. 认证服务生成一次性随机 `state` 和 PKCE 校验串（`code_verifier`）。浏览器通过有效期 5 分钟的 `myagent_feishu` Cookie 保存校验串，属性为 `HttpOnly`、`SameSite=Lax`、`Path=/api/auth/feishu`。数据库只保存用于校验的摘要、平台、应用 ID 和到期时间。
2. 浏览器随 302 跳转到 `https://accounts.feishu.cn/open-apis/authen/v1/authorize`，携带 `state` 及由校验串计算的 S256 挑战值。只请求登录身份，不申请额外 `scope`。
3. 飞书将浏览器重定向至网关回调地址。认证服务核对 `state`、应用、发起浏览器和有效期，删除匹配的授权尝试，拒绝过期或重复回调。随后向 `https://open.feishu.cn/open-apis/authen/v2/oauth/token` 提交包含 `code_verifier` 的 JSON [换取用户访问凭证](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/authentication-management/access-token/get-user-access-token)，调用 `https://open.feishu.cn/open-apis/authen/v1/user_info` [查询登录身份](https://open.feishu.cn/document/server-docs/authentication-management/login-state-management/get?lang=zh-CN)。飞书令牌不入库。参见 [OWASP 授权请求校验](https://cheatsheetseries.owasp.org/cheatsheets/OAuth2_Cheat_Sheet.html)。
4. 认证服务按 `(provider, app_id, open_id)` 查找身份。首次授权创建独立的本站用户及身份记录，以后用同一飞书应用和身份登录时复用原用户。昵称相同不会合并账号。切换应用 ID 后，原有身份映射不会自动转移。
5. 用户可用时，认证服务创建本站会话并签发与密码登录相同的两条 Cookie。浏览器随 303 返回前端根路径，调用 `/api/auth/me` 确认身份后进入工作台。

授权未完成时，后端以 303 返回前端的 `/?auth_error=…`。错误值包括 `cancelled`（取消）、`expired`（失效）、`verification`（PKCE 校验失败）、`disabled`（账号停用）、`unavailable`（服务不可用）、`forbidden`（权限不足）和 `failed`（其他失败）。返回前端的地址不包含授权码、令牌、平台原始错误或用户资料。

**令牌接口兼容性**　当前项目在 v3 换取令牌时复现 HTTP 400、飞书错误码 20049。另见 [飞书 SDK 问题记录 #230](https://github.com/larksuite/oapi-sdk-go/issues/230)。当前使用 v2，保留 S256 和浏览器绑定，单次授权只换取一次令牌。飞书已将 v2 标为历史版本。迁移 v3 时应使用新授权码验证真实登录和 PKCE 校验，不能仅依据模拟测试切换。

### JWT 验签、续期和退出

访问 JWT 的默认寿命为 300 秒。若调整 `MYAGENT_ACCESS_SECONDS`，网关与认证服务需使用同一值，范围为 1 至 300 秒。

| 凭证 | Cookie | 有效期与用途 |
| --- | --- | --- |
| 签名访问 JWT | `myagent_at`，`Path=/api` | 5 分钟，且不晚于设备会话绝对到期时间。网关本地验签 |
| 高强度随机刷新凭证 | `myagent_rt`，`Path=/api/auth` | 首次签发起 7 天绝对有效，每次使用后换新，数据库只保存随机凭证的 SHA-256 摘要 |

1. 认证服务以 RSA 私钥签发，网关使用公钥按 `RS256` 验签。[验签模块](../backend/common/security.py)核对类型 `at+jwt`、签发方 `myagent-auth`、受众 `myagent-api`、用户 `sub`、设备会话 `sid`、唯一标识 `jti`、签发及过期时间 `iat/exp`。拒绝缺失或不合规的声明。载荷不含密码、应用密钥或平台令牌。参见 [RFC 8725](https://www.rfc-editor.org/rfc/rfc8725.html#section-3)。
2. 网关不信任客户端自报的身份头。转发至认证服务时由网关注入内部 `X-Gateway-Secret`。认证服务除 `/health` 外均核对该凭证，失败返回 403 `GATEWAY_REQUIRED`。后续业务服务应复验访问令牌，在每次读写时以 `sub` 校验记录归属，参见 [OWASP 对象授权](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)。
3. `/me` 返回 401 时，浏览器合并同页并发的身份检查，只调用一次 `/refresh`。204 后原请求最多重试一次。续期也为 401 则清空用户资料并回到登录页，未登录访客留在登录页。登录、注册、续期和退出本身不触发自动重试。网络故障允许手动重试。
4. 刷新时锁定当前设备会话及凭证行，复查用户、会话、摘要和期限。在同一事务消费旧凭证并插入新摘要。重放已消费凭证时提交该设备的撤销记录，再返回 401，避免异常回滚撤销操作。严格轮换下多个标签页重复刷新可能导致重新登录，联调需覆盖并发。参见 [RFC 9700 §4.14](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14)。
5. 退出撤销当前设备会话，按原路径设置 `Max-Age=0` 清理 Cookie。已撤销的会话或禁用用户不能通过当前用户查询与续期检查。后续若业务接口仅在本地验签，旧 JWT 可能继续有效，最长 5 分钟。需要即时撤销的操作应额外核验会话状态。

## 4. 浏览器与网关边界

- 本地统一使用 `localhost`。3000 和 8000 端口跨源但同站。浏览器请求带 `credentials: "include"`，网关仅允许 `http://localhost:3000`，显式允许凭证、所需方法和请求头。不要使用 `*`。参见 [FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/) 与 [Fetch 凭证说明](https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API/Using_Fetch#including_credentials)。
- 两条本站会话 Cookie 均设置 `HttpOnly`、`SameSite=Lax`，不设置 `Domain`。前端来源为 HTTPS 时启用 `Secure`。[Cookie 不按端口隔离](https://www.rfc-editor.org/rfc/rfc6265.html#section-8.5)，普通 HTTP 配置仅适合可信本机环境。
- 网关独立转发每条 `Set-Cookie`。飞书授权与回调支持指定的重定向，普通账号接口遇到意外重定向、上游无法连接或 5xx 时返回 503。
- 对密码登录、注册、刷新、退出等 POST 请求，网关严格比对 `Origin` 的协议、主机和端口。仅在缺少该头时解析 `Referer` 的来源作为备选，二者均缺失、非法、来源为 `null` 或不匹配均返回 403。飞书授权回调独立校验 `state` 和浏览器凭证。参见 [OWASP CSRF 防护](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
- 网关响应使用 `Cache-Control: no-store`。网关访问日志仅记录请求方法、路由模板、耗时及状态码。开发命令关闭 Uvicorn 默认访问日志，避免记录完整查询串。

## 5. PostgreSQL 表与约束

[账号脚本](../backend/sql/auth/001_accounts.sql)与[飞书脚本](../backend/sql/auth/002_feishu.sql)在 `myagent` 数据库的 `auth` 模式初始化六张表。[会话名称脚本](../backend/sql/auth/003_session_provider_name.sql)为新旧数据库补充可空字段 `user_sessions.provider_name`，记录本次第三方登录的名称，本地登录留空。用户主键用自增 `BIGINT`，时间用 `TIMESTAMPTZ`。

| 表 | 字段与约束 |
| --- | --- |
| `users` | `id` 主键，`nickname`、`status`（active/disabled）、`register_source`（当前写入 local 或 feishu）、`created_at`、`updated_at`，`avatar` 和 `last_login_at` 可空 |
| `user_passwords` | `user_id` 主键并关联用户，`username` 规范化后唯一，`password_hash`、`created_at`、`updated_at` |
| `user_sessions` | `id` 主键对应 JWT 的 `sid`，`user_id` 外键，`login_type`、`created_at`、`expires_at`，`revoked_at` 可空。每次成功登录创建一行，不保存访问 JWT |
| `refresh_tokens` | `id` 主键，`session_id` 外键，`token_hash` 唯一，`issued_at`、`expires_at`，`used_at` 可空。每个会话最多一条未消费记录，旧摘要保留至会话到期以识别重放 |
| `user_identities` | `id` 主键，`user_id` 关联用户，`provider`、`app_id`、`open_id` 联合唯一，另有 `tenant_key`、`union_id` 和 `created_at` |
| `oauth_attempts` | `state_hash` 主键，`provider`、`app_id`、`browser_hash`、`expires_at`。成功校验后删除记录 |

会话表按 `user_id`、刷新表按 `session_id` 建索引，另为两张表的 `expires_at` 建索引。`uq_refresh_current` 对 `used_at IS NULL` 的行限制每会话至多一条。并发注册与凭证轮换使用[唯一约束](https://www.postgresql.org/docs/current/ddl-constraints.html)与[行级锁](https://www.postgresql.org/docs/current/explicit-locking.html)。

## 6. 联调完成的判断

本地账号需检查注册、登录、身份查询、续期和退出，以及密码错误、用户名冲突、禁用、刷新凭证重放、跨源和服务异常。飞书另需验证真实应用的回调配置、用户可用范围、首次与重复登录和取消授权。账号绑定和业务资源归属在对应服务接入后另行验收。完整操作见[开发步骤与验收清单](implementation.md)。
