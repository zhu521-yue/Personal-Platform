# 锋锋工作台

电脑端支持本地账号注册、密码登录和飞书授权登录。两种登录方式共用本站的会话续期和退出功能。注册或登录成功后自动进入[工作台首页](http://localhost:3000/workspace.html)。已有有效会话时，打开登录页也会直接进入工作台。

工作台左下角显示本次登录的本地用户名或飞书名称，点击可查看全名和退出登录。其余七个入口暂未开放。右侧的金融、法律、AI、机器学习面板各显示最近 10 篇论文。点击任意一行，在新标签页打开论文详情。各面板可以单独切换到“热点动态”，AI 和机器学习还有“厂商研究”。

每天北京时间 **07:00** 开始更新，周末照常。四个领域统一切换，本机只保留最新一份数据。当天错过更新时间，服务会在当天 07:00 后首次启动时补一次。当天重新登录或刷新页面不会触发重新采集。数据来源和离线行为见[领域动态](docs/development.md#7-工作台领域动态)。

## 本机启动

首次配置 Python 环境和 PostgreSQL 请看[运行和验收](docs/implementation.md)。已配置的电脑在项目根目录用 PowerShell 执行以下命令。

```powershell
docker compose --env-file docker/.env -f docker/compose.yaml up -d --wait postgres
.\.venv\Scripts\python.exe -m backend.run_local
```

看到 `Ready` 后，使用 Chrome 打开[登录页](http://localhost:3000/)。系统无预设账号。

- **本地账号**　首次使用请点“立即注册”。账号为 4–32 位英文字母、数字或下划线，忽略大小写。密码为 8–128 个字符，保留首尾空格。
- **飞书登录**　按[运行和验收](docs/implementation.md#6-飞书登录配置与验收)在 `.local/feishu.env` 配置应用凭证及回调地址，重启服务并用应用可用范围内的账号完成授权。首次授权会创建独立账号，与本地账号不自动合并。未配置飞书时仍可使用本地账号。

启动器复用已有的数据库和密钥，启动认证服务（8001）、工作台服务（8009）、网关（8000）和前端（3000）。如果 3000 已在提供本项目的页面，会复用现有前端。按 `Ctrl+C` 可停止本次启动的进程。请勿提交 `docker/.env` 和 `.local/` 中的口令与密钥。

## 开发与测试

后端按职责分为 [control](backend/control/)（接口）、[service](backend/service/)（业务逻辑）和 [mapper](backend/mapper/)（数据访问）。每层都有 `auth` 和 `workspace` 两个子包，分别对应独立运行的认证服务和工作台服务。各层的代码位置见[后端目录与职责](docs/development.md#后端目录与职责)。

- [接口和数据库设计](docs/development.md)介绍网关与两个服务的分工、JWT 校验和会话撤销。
- [前端设计](docs/frontend.md)说明电脑端布局、表单校验与身份检查。[静态预览](http://localhost:3000/preview.html)只展示表单，不会创建账号。
- [本地账号测试](backend/tests/test_auth.py)和[飞书登录测试](backend/tests/test_feishu.py)通过临时 PostgreSQL 库与独立服务端口运行。测试完成后自动清理临时数据。飞书真实授权仍需在应用后台配置后单独验证。
- [工作台数据测试](backend/tests/test_workspace_feed.py)、[网关测试](backend/tests/test_workspace_gateway.py)和[会话联调](backend/tests/test_workspace_session.py)验证分类、缓存和登录保护，测试时不访问外部论文站点。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
```
