'use strict';
(function (root) {
  function csrfFromCookie(cookie) {
    const item = String(cookie || '').split(';').map(s => s.trim()).find(s => s.startsWith('aql_csrf='));
    return item ? item.slice('aql_csrf='.length) : '';
  }
  function createClient({fetchImpl = (...args) => fetch(...args), getCsrf = () => '', onConnection = () => {}, onUnauthorized = () => {}, timeoutMs = 15000} = {}) {
    let status = 'connecting';
    function signal(value) { status = value; onConnection(value); }
    async function request(path, options = {}) {
      const {timeoutMs: limit, ...config} = options;
      const method = (config.method || 'GET').toUpperCase();
      const mutation = !['GET', 'HEAD', 'OPTIONS'].includes(method);
      const multipart = typeof FormData !== 'undefined' && config.body instanceof FormData;
      const headers = {'X-CSRF-Token': getCsrf(), ...config.headers};
      if (config.body && !multipart) {
        headers['Content-Type'] = 'application/json';
        config.body = JSON.stringify(config.body);
      }
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), limit ?? (multipart ? 120000 : timeoutMs));
      try {
        const response = await fetchImpl(path, {...config, headers, signal: controller.signal});
        let result;
        try { result = await response.json(); }
        catch {
          if (response.ok) {
            signal('degraded');
            throw Object.assign(new Error('服务返回了异常内容，请检查后端日志'), {status: 502, uncertain: mutation});
          }
          result = {detail: `HTTP ${response.status}`};
        }
        signal(response.status >= 500 ? 'degraded' : 'online');
        if (!response.ok) {
          if (response.status === 401 && path !== '/api/login') onUnauthorized();
          const detail = Array.isArray(result.detail) ? result.detail.map(x => x.msg).join('; ') : result.detail;
          throw Object.assign(new Error(detail || `请求失败 (${response.status})`), {status: response.status});
        }
        return result;
      } catch (error) {
        if (error.status) throw error;
        signal('offline');
        const message = mutation
          ? '连接中断或请求超时，提交结果尚未确认。恢复后先检查记录，再决定是否重试；平台未自动重复提交。'
          : '连接中断或请求超时。已保留当前页面，请检查后端服务后重试。';
        throw Object.assign(new Error(message), {transport: true, uncertain: mutation});
      } finally { clearTimeout(timer); }
    }
    return {request, getStatus: () => status};
  }
  root.QualityTransport = {createClient, csrfFromCookie};
  if (typeof module !== 'undefined' && module.exports) module.exports = {createClient, csrfFromCookie};
})(globalThis);
