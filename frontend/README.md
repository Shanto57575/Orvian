# Orvian Frontend

React 19, TypeScript (strict), Vite, Tailwind CSS v4 and TanStack Query.

```powershell
pnpm install
pnpm run dev        # http://localhost:5173, proxies /api to http://127.0.0.1:8000
```

Checks (also run in CI): `pnpm run lint`, `format:check`, `typecheck`, `test`, `build`, and
`test:e2e` (Playwright in installed Chrome, against a mocked API).

| Folder             | What is in it                                                     |
| ------------------ | ----------------------------------------------------------------- |
| `src/api`          | Calls to the backend; `apiFetch` adds cookies and the CSRF header |
| `src/components`   | `auth`, `chat`, `company`, `documents` and shared `ui`            |
| `src/lib`          | Formatting and other plain functions                              |
| `public/templates` | CSV templates; a backend test checks that they import             |
| `e2e`              | Browser tests and the mocked API                                  |

The Markdown renderer loads separately (`LazyAnswerMarkdown.tsx`). Security headers for the
deployed site are in `vercel.json`.
