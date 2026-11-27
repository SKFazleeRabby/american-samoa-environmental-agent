import { defineConfig, loadEnv } from 'vite';
import { fileURLToPath } from 'node:url';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, fileURLToPath(new URL('.', import.meta.url)), '');
  const proxy = {
    '/api/v1/chat': {
      target: env.DASHBOARD_API_PROXY_TARGET || 'http://127.0.0.1:8000',
      changeOrigin: true,
      timeout: 300000,
      proxyTimeout: 300000,
    },
    '/api': {
      target: env.DASHBOARD_API_PROXY_TARGET || 'http://127.0.0.1:8000',
      changeOrigin: true,
      timeout: 65000,
      proxyTimeout: 65000,
    },
  };
  return { server: { proxy }, preview: { proxy } };
});
