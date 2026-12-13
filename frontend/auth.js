// 只有指定的电脑端站点能向本机网关提交账号，文件和内嵌预览保留本地校验。
const gatewayOrigin = "http://localhost:8000";
const auth = (() => {
  let checking = null;
  const enabled = location.origin === "http://localhost:3000" && window.self === window.top;
  const messages = {
    401: "账号或密码错误，请重新输入。",
    403: "当前无法访问，请检查登录地址或联系管理员。",
    409: "这个账号已注册，请更换账号或返回登录。",
    413: "输入内容过长，请检查账号和密码。",
    422: "账号或密码格式不正确，请检查后重试。",
    429: "操作过于频繁，请稍后重试。",
  };

  async function request(route, method, data) {
    if (!enabled) throw new Error("当前为静态预览，尚未连接认证服务。");
    let response;
    try {
      response = await fetch(gatewayOrigin + "/api/auth/" + route, {
        method,
        credentials: "include",
        cache: "no-store",
        redirect: "error",
        signal: AbortSignal.timeout(12000),
        headers: data ? { "Content-Type": "application/json" } : {},
        body: data ? JSON.stringify(data) : undefined,
      });
    } catch {
      throw new Error("无法连接登录服务，请检查网络后重试。");
    }
    if (!response.ok) {
      const { status } = response;
      const body = await response.json().catch(() => null);
      const message = body?.code === "ACCOUNT_DISABLED" ? "账号已停用，请联系管理员。" : messages[status];
      const error = new Error(message || "登录服务暂时不可用，请稍后重试。");
      error.status = status;
      throw error;
    }
    if (route === "refresh" || route === "logout") {
      if (response.status !== 204) throw new Error("服务响应异常，请重试。");
      return;
    }
    const result = await response.json().catch(() => null);
    if (!result?.user?.id || typeof result.user.nickname !== "string") {
      throw new Error("无法确认账号信息，请重试。");
    }
    return result.user;
  }

  // 同一页面内合并整个查询，避免迟到的 401 再次轮换凭证。
  function currentUser() {
    if (!enabled) return Promise.resolve(null);
    // 同一站点的多个标签页共用 Cookie。排队后再检查身份，以免重复使用旧刷新凭证。
    checking ??= (navigator.locks
      ? navigator.locks.request("myagent-session", checkIdentity)
      : checkIdentity()).finally(() => { checking = null; });
    return checking;
  }

  async function checkIdentity() {
    try {
      try {
        return await request("me", "GET");
      } catch (error) {
        if (error.status !== 401) throw error;
      }
      await request("refresh", "POST");
      return await request("me", "GET");
    } catch (error) {
      if (error.status === 401) return null;
      throw error;
    }
  }

  return {
    enabled,
    currentUser,
    authenticate: (register, data) => request(register ? "register" : "login", "POST", data),
    logout: () => request("logout", "POST"),
    authorizeFeishu() {
      if (!enabled) return false;
      location.assign(gatewayOrigin + "/api/auth/feishu/login");
      return true;
    },
  };
})();
