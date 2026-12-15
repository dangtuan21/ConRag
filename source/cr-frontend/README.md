# cr-frontend

The ConRAG web chat (FR-UI-1): React + TypeScript, built with Vite. No UI libraries.

- **Sign-in** with an allow-listed work email (checked by `cr-backend`).
- **Project selector** ("All projects" or one project); the choice is remembered in the browser.
- **Streamed answers**, with a Stop button.
- **Citations:** every `[n]` in the answer is a chip that opens the cited Confluence page at the cited section, and a Sources list under the answer shows title, section, space and last-updated date.
- **"Not in the documentation"** state when `cr-ai` finds no sourced answer, with the hook for the Question Queue (disabled until that step is built).

```
App
 ├─ Login            email (+ optional password) -> POST /api/auth/login
 └─ Chat             header: project selector, new chat, user, sign out
     ├─ turns        question bubble + Answer
     │   └─ Answer   streamed Markdown subset, [n] chips, Sources, not-found box
     └─ composer     Enter to ask, Shift+Enter for a new line
```

`src/api.ts` holds every call to the backend. `/api/ask` is a POST that returns server-sent events, so the stream is read with `fetch` and parsed by hand (EventSource only supports GET).

## Run

Needs Node.js 20.19+ or 22.12+.

```bash
npm install
npm run dev      # http://localhost:5173, /api is proxied to cr-backend on :8001
npm run build    # writes dist/, which cr-backend serves on http://localhost:8001
```
