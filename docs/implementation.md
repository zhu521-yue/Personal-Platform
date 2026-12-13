# 锋锋工作台 · 登录与工作台运行和验收

本地账号可以独立使用。飞书登录还需在飞书后台配置应用并用真实账号验证，详见[第 6 节](#6-飞书登录配置与验收)。认证流程见[开发设计](development.md)，界面与预览模式见[前端设计](frontend.md)。

## 1. 准备本机环境

在项目根目录用 PowerShell 操作。需要 Python 3.12 和可用的 Docker Compose。若已有合适的 `.venv`，跳过创建虚拟环境的命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

沿用已有的 `docker/.env`，其中 `MYAGENT_PG_PASSWORD` 必须与本机数据库角色 `myagent` 的口令一致。全新环境需要在该文件中分别配置 `MYAGENT_PG_ADMIN_PASSWORD`、`MYAGENT_PG_PASSWORD`、`MYAGENT_REDIS_PASSWORD` 和 `MYAGENT_MILVUS_PASSWORD`。Compose 在解析配置时检查这四项，账号模块运行时只需启动 `postgres`。

请确认当前终端没有另行设置指向其他数据库的 `MYAGENT_DATABASE_URL`，该值会覆盖默认连接。不要在文档、日志或前端中写入口令。

```powershell
docker compose --env-file docker/.env -f docker/compose.yaml up -d postgres
docker compose --env-file docker/.env -f docker/compose.yaml ps postgres
```

等待 `postgres` 状态变为 `healthy`。如果使用第 2 节的日常启动命令，启动器会自动执行初始化。分别调试各进程时先手动初始化。

```powershell
.\.venv\Scripts\python.exe -m backend.setup_db
```

初始化连接本机 `127.0.0.1:5432` 的 `myagent` 库，依次执行 [001_accounts.sql](../backend/sql/auth/001_accounts.sql)、[002_feishu.sql](../backend/sql/auth/002_feishu.sql) 和 [003_session_provider_name.sql](../backend/sql/auth/003_session_provider_name.sql)，建立六张表并补充会话的第三方登录名称。项目根目录 `.local/` 存放 RSA 密钥和内部服务凭证。初始化可重复执行，保留已有密钥。该目录只在本机使用，不提交到仓库。

## 2. 启动服务

**日常运行**　数据库就绪后，可一次启动认证服务、工作台服务、网关和前端。

```powershell
.\.venv\Scripts\python.exe -m backend.run_local
```

**分别调试**　如果要独立重启某个进程，不要同时使用上面的启动器。在四个终端分别执行以下四条命令，从上到下依次启动认证服务、工作台服务、网关、静态前端。每个终端都从项目根目录运行。

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.control.auth.main:app --host 127.0.0.1 --port 8001 --no-proxy-headers --no-access-log
.\.venv\Scripts\python.exe -m uvicorn backend.control.workspace.main:app --host 127.0.0.1 --port 8009 --no-proxy-headers --no-access-log
.\.venv\Scripts\python.exe -m uvicorn backend.gateway.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
python -m http.server 3000 --bind 127.0.0.1 --directory frontend
```

使用桌面 Chrome 打开 [http://localhost:3000/](http://localhost:3000/)。请保留地址中的 `localhost`，认证请求只接受约定的前端来源。浏览器将请求发送到 `http://localhost:8000`，无需修改前端开关。结束使用时可在启动终端按 `Ctrl+C`。

| 入口 | 用途 |
| --- | --- |
| [本机登录页](http://localhost:3000/) | 首次访问自动检查身份。点击“立即注册”切换到注册表单，提交成功后在本机创建账号，已有账号可直接登录 |
| [工作台首页](http://localhost:3000/workspace.html) | 认证成功后显示左侧导航和四个领域面板。点击左下角的登录名称查看全名或退出。匿名访问回到登录页 |
| [电脑端预览](http://localhost:3000/preview.html) | 只查看表单和布局。此页内嵌表单与直接打开的本地 HTML 文件都不会发送凭据 |
| [网关健康检查](http://localhost:8000/health) | 检查网关是否响应。完整账号流程还需要认证服务与数据库就绪 |

只看页面时可单独启动静态前端并打开电脑端预览。使用 Chrome 参考 1366×768、1920×1080 等常见电脑分辨率，缩窄窗口检查控件可用、错误提示清晰、表单不被遮挡。

## 3. 手动检查本地账号和工作台首页

使用独立的测试账号。通过正式登录页创建的数据会保留在 `myagent` 库。推荐先打开 Chrome 开发者工具的“网络”面板，只观察路径和状态码，避免复制密码或 Cookie。

1. 在没有本站登录记录的窗口打开登录页。`GET /api/auth/me` 返回 401 后，前端只尝试一次 `POST /api/auth/refresh`。两者均为 401 表示未登录，应停留在登录表单。
2. 点击“立即注册”，填写未使用的账号和符合要求的密码。两次密码不一致时应提示错误并阻止提交。修正后注册成功应返回 201，自动进入 `/workspace.html`，`/me` 返回 200。
3. 对照[工作台参考图](../exec-c39151d3-dc7b-4997-b979-d7236f64c5d0.png)，检查左侧上方五个、下方三个入口，右侧两行两列依次显示金融、法律、AI、机器学习领域的论文与动态。左下角显示本地用户名，其余七个入口点击后提示暂未开放。
4. 保持登录状态重新打开登录页，应直接进入工作台。等待短期访问令牌过期后刷新，预期依次看到 `/me` 401、`/refresh` 204、`/me` 200。点击左下角用户名，确认弹窗显示完整账号。
5. 点击“退出登录”应收到 204 并回到登录页。重新访问工作台或按后退键均不能展示之前的用户资料。
6. 使用错误密码登录应提示账号或密码错误。输入正确密码后登录应返回 200 并自动进入同一工作台。
7. 退出后在登录和注册表单之间切换，确认两种状态下都只有一个“飞书登录”入口，与主按钮等宽。飞书未配置时，点击飞书登录应返回不可用提示，仍可使用本地账号。配置后按第 6 节检查真实授权。

## 4. 运行后端测试

安装第 1 步的依赖，启动本机 Compose PostgreSQL 并确认口令配置有效。[账号测试](../backend/tests/test_auth.py)和[飞书登录测试](../backend/tests/test_feishu.py)自行初始化临时密钥和表，不依赖常驻服务或主库已完成初始化。飞书测试使用本机模拟授权结果，无需真实应用凭证。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
```

测试在当前 PostgreSQL 容器内创建以 `myagent_test_` 开头、包含随机标识的临时数据库，在本机动态端口运行测试服务。正常结束时停止测试进程并清理本次创建的临时库和临时密钥。强行中断可能遗留临时库，排查时应核对具体库名，保留 `myagent` 主库。

下表用于回归验收。实际测试覆盖和结果以本机命令输出及浏览器检查记录为准。

| 场景 | 操作 | 预期 |
| --- | --- | --- |
| 注册边界 | 测试账号长度 3、4、32、33 和密码长度 7、8、128、129 | 前端阻止不符合条件的提交。直接向 API 提交越界字段返回 422 |
| 账号唯一性 | 对 `Demo_01` 与 ` demo_01 ` 并发注册 | 同一规范化账号只创建一个用户，重复请求返回 409 |
| 登录失败 | 分别使用错误密码和不存在的账号 | 均为 401，无新会话，页面提示一致 |
| 身份核验 | 缺少访问凭证或令牌签名错误时查询 `/me` | 返回 401，不展示用户信息 |
| 来源校验 | 从不受信任的来源发起登录写请求 | 网关拒绝不符合来源约定的请求 |
| 刷新轮换 | 对同一设备再次使用已消费的刷新凭证 | 会话撤销，不能继续续签，其他设备不受影响 |
| 飞书接口响应 | [模拟令牌交换、身份查询及错误响应](../backend/tests/test_feishu_client.py) | 应用未安装或无权使用时提示权限不足，缺少有效身份时拒绝登录 |
| 飞书身份归属 | 同一身份首次、重复和并发登录 | 只创建一个飞书用户，不与本地账号自动合并 |
| 飞书回调校验 | 模拟不同浏览器、重复提交、取消及过期 | 未通过校验的回调不会创建会话，取消后不能再次使用该次授权 |
| 账号禁用 | 禁用测试账号后重新检查身份和续期 | 不能读取当前用户资料或继续续期 |
| 请求过频 | 触发网关来源限制或账号密码尝试限制 | 返回 429，页面提示稍后重试，不反复续期 |
| 网络异常 | 分别停止认证服务或网关，再恢复 | 服务不可用或连接失败均可重试，不会误报登录成功 |

## 5. 本地排障

| 现象 | 优先检查 |
| --- | --- |
| 连接数据库失败 | 检查 `postgres` 是否健康、5432 端口是否冲突、`docker/.env` 配置是否与现有数据库一致。勿通过删除数据卷来解决口令问题 |
| 服务提示缺少配置或密钥 | 确认位于项目根目录、使用项目 `.venv`，数据库就绪后重新执行 `backend.setup_db` |
| 点击登录没有认证请求 | 检查是否在 `file:`、预览页内嵌表单或其他来源。打开 `http://localhost:3000/` 并确认本地表单校验通过 |
| 出现 403 或跨源错误 | 核对前端地址的协议、主机和端口，避免混用 `127.0.0.1` 与 `localhost`。请勿禁用浏览器安全检查 |
| 登录后又回到登录页 | 检查登录响应是否设置了两条 Cookie，`/me` 是否携带访问 Cookie，检查密钥是否匹配、系统时间是否准确 |
| 连续 401 | 未登录时首页的一次 `/me` 和一次 `/refresh` 均为 401 属正常现象。已登录时检查刷新凭证是否过期，或多个标签页是否同时续期 |
| 503 或无法连接 | 区分前端 3000、网关 8000、认证服务 8001、工作台服务 8009 和 PostgreSQL 5432 是否分别可用。查看对应终端中的脱敏错误 |

## 6. 飞书登录配置与验收

### 个人开发者可以先做什么

使用飞书个人身份登录[飞书开发者后台](https://open.feishu.cn/app)，创建自建应用“锋锋工作台”。[飞书开放平台更新日志](https://open.feishu.cn/changelog?abilityType=Tool&lang=zh-CN)在 2023 年 9 月 18 日说明，个人用户创建的自建应用支持免审发布。如果使用企业身份，按所在组织的[发布与审核规则](https://open.feishu.cn/document/best-practices/intro-to-custom-app-review?lang=zh-CN)操作。

**能登录的用户取决于应用可用范围。** 个人应用免审只涉及发布流程。飞书的[第三方网站免登说明](https://open.feishu.cn/document/ukTMukTMukTM/uETOwYjLxkDM24SM5AjN?lang=zh-CN)列出了用户所在企业尚未安装应用的情况，[授权凭证说明](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/authentication-management/access-token/refresh-user-access-token-v3)也要求用户有权使用应用。无法使用飞书登录的用户仍可使用本地账号。

若要面向多个组织发布商店应用，按[服务商入驻](https://open.feishu.cn/document/uMzNwEjLzcDMx4yM3ATM/uUzNwEjL1cDMx4SN3ATM?lang=zh-CN)和[创建商店应用](https://open.feishu.cn/document/isv-guides/publish-your-app/step1-create-a-store-application?lang=zh-CN)的标准流程需要企业服务商资质。个人开发者可先用自己的自建应用验证登录。不能据此承诺所有飞书账号都能直接登录。

### 配置本机回调

1. 在应用的“开发配置 → 安全设置 → 重定向 URL”中添加 `http://localhost:8000/api/auth/feishu/callback`。填写网关的完整地址，保留协议、主机、端口和路径。以飞书后台校验结果为准。该地址仅供在运行本项目的电脑上联调。
2. 从“凭证与基础信息”取得同一应用的 App ID 和 App Secret，填入项目根目录下的 `.local/feishu.env`。不要在聊天、截图、前端或仓库中公开密钥。此登录流程不申请额外业务权限。

   ```dotenv
   FEISHU_APP_ID=
   FEISHU_APP_SECRET=
   FEISHU_REDIRECT_URI=http://localhost:8000/api/auth/feishu/callback
   ```

3. 在飞书后台确认应用已发布或可供测试，并确认测试账号在可用范围内。认证服务在启动时读取配置，修改后按第 2 节重启服务。无需修改前端代码。

### 在 Chrome 验证真实授权

1. 在未登录状态打开[本机登录页](http://localhost:3000/)，点击“飞书登录”。应经网关跳转至飞书官方授权页面。内嵌预览只提供说明。
2. 使用有权访问应用的账号授权。飞书回调抵达网关后，浏览器回到登录页，`/api/auth/me` 返回 200 后进入工作台。确认左下角显示本次授权的飞书名称，点击名称后可退出。调试时不要复制或分享完整回调 URL。
3. 用同一个飞书身份再次登录，确认 `/api/auth/me` 中的本站用户 ID 未改变。首次飞书授权创建独立用户，即使昵称与已有本地账号相同，也不会自动合并。更换飞书应用 ID 会改变身份匹配条件。
4. 取消授权或等待超过 5 分钟再确认，检查登录页的提示和重试。只有飞书把浏览器带回网关，本站才能显示回调错误。若飞书直接拦截，检查平台提示和应用可用范围。

| 现象或 `auth_error` | 排查办法 |
| --- | --- |
| `unavailable` | 确认应用凭证和回调地址已配置、认证服务已重启且能访问飞书。请求过于频繁时稍后重试 |
| 飞书拒绝重定向 | 比对后台登记的 URL 和 `FEISHU_REDIRECT_URI`，避免多余斜杠或使用前端端口 |
| `forbidden` 或飞书提示应用未安装 | 确认选择了正确的飞书身份、组织和已生效的应用版本，检查安装情况与可用范围 |
| `cancelled`、`expired` | 从同一浏览器重新发起登录，5 分钟内完成授权，不要复用回调链接 |
| `verification`（20049） | 令牌接口拒绝 PKCE 校验。确认网关与认证进程已更新，核对授权和换取令牌时使用的参数及版本。不要关闭校验或重试已用的授权码 |
| `disabled` | 检查本站用户状态，已停用账号须由管理员处理 |
| `failed` | 检查应用 ID 与密钥是否配对、认证服务能否访问飞书，再重新发起登录 |

网关的 303 表示浏览器已收到跳转指令。诊断时请看认证服务终端内 `Feishu token` 和 `Feishu user_info` 的 HTTP 状态及数字错误码。两次调用均成功后，再检查本站 `/me` 和会话状态。切勿打印响应正文、完整授权链接、Cookie 或密钥。

本地测试无法确认飞书实际批准的用户范围。真实账号授权与跨组织可用性需分别验证。已有账号绑定仍待开发。

## 7. 工作台领域动态验收

1. 运行第 2 节的本机启动器，确认[工作台服务](http://localhost:8009/health)返回正常。登录前请求[领域动态](http://localhost:8000/api/workspace/feed)应返回 401。直接访问 8009 的数据接口应返回 403。
2. 登录后检查四个面板的最新论文、来源和日期。各自滚动到最后一篇，再切换一个面板的栏目，其他三个面板保持原位置。点击标题或按 Enter，应在新标签页打开对应论文的详情页，原工作台不离开。
3. 查看“热点动态”以及 AI 和机器学习的“厂商研究”，核对标题与原文。每天北京时间 07:00 开始更新，周末照常，完成后四个领域一起切换。当天重启、刷新、重新登录和次日凌晨均沿用同一份内容。未出新刊的领域保留实际发表日期。
4. 每期只覆盖一次 `.local/workspace-feed.json`。遇到来源异常时保留相关栏目的上次可用内容，当天不重试。首次离线打开时会提示本地内容，跳转外站仍需要网络。若某个栏目持续显示旧日期，核查[数据来源](development.md#7-工作台领域动态)及服务端日志，网页结构变动也可能影响采集。
5. 退出后重新访问工作台应返回登录页。第 4 节的自动化测试同时检查已撤销会话、禁用账号和缓存恢复。
6. 在项目根目录执行 `.\.venv\Scripts\python.exe -m unittest backend.tests.test_workspace_feed.DailyFeedTests -v`，使用临时缓存和模拟时钟验证 07:00 前后、周末、重启补更、并发读取、来源失败和保存失败，无需调整电脑时间。
