# PharmaTrace web console

The Next.js operations console for PharmaTrace. See the [project README](../README.md) for the
overview and how to run the whole stack.

## How it talks to the backend

The console uses a backend-for-frontend pattern, so the browser never holds an access token:

- `src/app/api/auth/login` and `logout` sign in against the FastAPI backend and keep the session in httpOnly cookies.
- `src/app/api/backend/[...path]` forwards `/api/v1/*` requests only, adds the access token, and renews it with the refresh cookie when it expires. When a session has ended, it clears the cookies.
- `src/middleware.ts` sends signed-out visitors to the sign-in page.
- `src/lib/api/schema.d.ts` is generated from the backend's OpenAPI schema, so every request and response is typed.

## Layout

| Path | Contents |
|---|---|
| `src/app/(auth)/` | Sign-in, registration, forgot and reset password |
| `src/app/(app)/` | One folder per screen: dashboard, inventory, batches, receiving, approvals, cold chain, compliance, audit, reports, administration |
| `src/components/ui/` | Shared building blocks: dialogs with an unsaved-changes guard, tables, filters, form controls |
| `src/components/app/` | Application shell, navigation, shared domain components |
| `src/lib/` | API client, auth and permission hooks, error messages, formatting helpers |

## Commands (from this folder)

```bash
cp .env.example .env.local     # BACKEND_URL: where the Next.js server reaches the API
npm ci
npm run dev                    # development server on http://localhost:3001
npm run preview                # production build served on port 3001
npm run typecheck && npm run lint && npm test
npm run gen:api                # regenerate the typed client (backend running on port 8000)
```

The Docker image (`Dockerfile`) builds the standalone server output and runs as a non-root user.
