# J45-HUB-001 — Signed-in saved-project acceptance result

Status: **blocked on environment**. Design acceptance is not closed.

This record covers the live Instrument Hub walkthrough required after [PR #590](https://github.com/HanzoRazer/luthiers-toolbox/pull/590). It does not change application behavior, weaken auth, or grant machining authority.

## Pinned build

| Item | Value |
|---|---|
| Reviewed PR head | `2b12ae7c51210154180daef0e6ff0e6bfb1a3014` |
| Merge commit on `main` | `8ae3f049f4f7acaacc5baf25fbfbf396958533cb` |
| Tree vs reviewed head | identical |
| Hosted checks on reviewed head | 48 success, 1 skipped (`trending`) |
| Review on reviewed head | owner review recommended approve after the `model_id` compatibility fix |
| Environment alias | local cloud VM: API `127.0.0.1:8010`, client `127.0.0.1:5173` |
| Frontend / backend tree | both served from the reviewed/merged tree |

## Environment gate

The live run stopped here. No approved non-production Supabase tenant, database, or disposable owner account was available. Auth was not bypassed. Production was not repointed. No credentials were committed.

| Check | Observation |
|---|---|
| Client sign-in | `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` unset. `/auth/login` shows `Authentication is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.` |
| API auth mode | running process uses `AUTH_MODE=header` from the cloud start script |
| Database | repo `.env` `DATABASE_URL` is the placeholder host `db.your-project.supabase.co` |
| Persistence | authenticated-shaped `POST /api/projects` returned HTTP 500. Log: `failed to resolve host 'db.your-project.supabase.co'` |
| Migrations | API startup log: `DB migrations: skipped (RUN_MIGRATIONS_ON_STARTUP not enabled)` |
| Local Postgres | no listener on 5432 or 54322 |
| Proxy | Vite `/api` targets `http://localhost:8010`. `GET /api/health` through the client returned 200 |
| Matching SHA | workspace was moved to `8ae3f049`. The merge tree matches reviewed head `2b12ae7c` |

Owner of the failing step: environment owner. Required values stay outside Git: approved `DATABASE_URL`, `AUTH_MODE=supabase`, `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, applied migrations, and a disposable owner account on a non-production tenant.

## No-secret preflight

Run these checks before a later live attempt. Record only set / unset / placeholder / reachable. Do not print values.

1. Client process has non-placeholder `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`.
2. `/auth/login` does not show the unconfigured-auth warning.
3. API process uses `AUTH_MODE=supabase` with a non-placeholder JWT secret and project URL.
4. `DATABASE_URL` resolves and accepts a connection. The host is not `db.your-project.supabase.co`.
5. Project migrations have been applied.
6. API and client are the same pinned `main` SHA.
7. Vite `GET /api/health` returns 200 from the intended API.
8. Unauthenticated `POST /api/projects` returns 401.

## Acceptance cases

| Case | Result | Observation |
|---|---|---|
| Owner creates and reloads canonical J-45 | blocked | Sign-in is unconfigured. Seed `POST /api/projects` cannot persist against the placeholder database host. |
| Canonical Body view | blocked | No saved project UUID. Hub was not opened as an owner. |
| Binding estimate | blocked | Existing design/API surface was not called with a saved project. |
| Edited J-45 | blocked | No disposable owner session, so the edited control was not created. |
| Signed-out or different owner | observed refusal, live suite incomplete | Unauthenticated `POST /api/projects` returned 401 `Not authenticated`. Signed-out `/instrument-hub/00000000-0000-0000-0000-000000000000` showed `Could not load project.` / `Not authenticated` and no geometry. A different-owner account was not available. |
| Safety and compatibility | automated only | On `8ae3f049`: API suite 147 passed. Client suite 38 passed. These results do not replace the browser run. |

## Holds left unchanged

- J-D6 remains 0.0 mm.
- MLD-005 and MLD-006 remain closed.
- Row 148 remains open.
- IDC remains offline.
- Machining authorization remains closed.
- Brunel v5 drawing and reviewed mould fixture were not changed.
- Top/back design and the separate neck order were not started.
- No NC generation or shop proof.

## Next step

Supply the approved non-production auth tenant, reachable database, migrations, matching client/API SHA, and disposable owner account. Then rerun the live cases from this order. Do not treat header auth, a placeholder database, or the automated suite as signed-in acceptance.
