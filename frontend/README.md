# SATIM Pulse · operator console

React 18 + Vite + Tailwind + Recharts. Linked to the TechnoCraft backend: all calls go to
`/api/console/*` (proxied by nginx in Docker and by Vite in development) and the proxy
attaches the backend `API_TOKEN` itself, so the console opens straight on the dashboard (no sign-in).

```bash
npm install
npm run dev      # http://localhost:5173, proxies /api to http://127.0.0.1:8000 (VITE_PROXY_TARGET to change)
npm run build    # tsc + vite build -> dist/ (served by nginx, see Dockerfile and nginx.conf)
```

Screens: Overview, Triage queue, Anomalies and day explanation, Merchants and brief,
Transactions, Root cause, Look ahead, Model lab, Ask the dashboard. See the root README.
