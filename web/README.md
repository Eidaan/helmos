# Helmos web

The web front end for Helmos, the open-source (Apache-2.0) agent-native ERP.
Next.js 15 (App Router), TypeScript strict, Tailwind CSS v4, lucide-react. Client-rendered;
it talks to the FastAPI backend with a session in an HttpOnly cookie, so no script can read it.

## Run it

```bash
cp .env.example .env.local   # optional; defaults to http://localhost:8000
npm install
npm run dev                  # http://localhost:3000
```

The backend must be running (default `http://localhost:8000`) and allow CORS from
`http://localhost:3000`. "Try the demo" on the sign-in page opens the demo company when the
server has it switched on.

| Script              | What it does                    |
| ------------------- | ------------------------------- |
| `npm run dev`       | Dev server with hot reload      |
| `npm run build`     | Production build                |
| `npm run start`     | Serve the production build      |
| `npm run lint`      | ESLint (next/core-web-vitals)   |
| `npm run typecheck` | `tsc --noEmit`                  |

`NEXT_PUBLIC_API_URL` sets the backend base URL (without `/api`). It is read at build time.
Left unset, a production build calls the API on its own origin (`/api/...`), and the dev server
calls `http://localhost:8000`.

## Layout

```
app/
  welcome/               public landing page (signed-out visitors to / land here)
  login/                 sign in (password, Google, demo), company picker
  signup/                new account and company; finishes a Google sign-up
  forgot-password/       ask for a reset link
  reset-password/        choose a new password from the emailed link
  auth/callback/         where Google sign-in returns with a token
  (app)/                 signed-in shell (sidebar, user menu, Cmd+K palette)
    page.tsx             Agent Inbox (home)
    today/               key numbers and receivables ageing
    sales/               quotes, orders, invoices, payments, customers
    sales/[kind]/[id]/   document and customer detail
    agents/              agents, Trust page per agent, run traces
    audit/               hash-chained audit trail and chain check
components/              UI pieces: schema-driven payload form, evidence, sheets, palette
lib/api.ts               typed API client, one function per endpoint
lib/types.ts             API types derived from real responses
```

## Keyboard

`Cmd/Ctrl+K` or `/` opens the palette (navigate, or ask the read-only `ask` agent).
`g` then `i`/`t`/`s`/`a`/`u` jumps to Inbox, Today, Sales, Agents, Audit.
In the inbox: `J`/`K` move, `A` approve, `E` edit, `R` reject, `D` dismiss a flag, `Esc` close.
On Sales: `N` starts a new sales order.

## Notes

- Money arrives as decimal strings and is formatted with `en-IN` grouping (₹1,13,167.00).
- Payload forms in the inbox are generated from the command's JSON schema (`schema` on the
  inbox item). Edit and approve sends the edited payload; the diff is shown first.
- Dismissing a flag uses the approve endpoint, which the backend treats as "dismissed"
  (acknowledged) rather than "rejected", so it does not count against the agent.
- No service worker; the manifest and SVG icons make it installable as a light PWA.

## Design

The look comes from the counting house: bound ledgers, carbon-copy vouchers and the checker's stamp.

- Type: IBM Plex Sans for the interface, IBM Plex Mono for amounts, ids and meta (self-hosted via Fontsource).
- Colour: graphite neutrals, one ember accent for the primary action and the selection.
- The one rich moment is the Agent Inbox proposal, set as a voucher slip with a ledger's double margin rule. Approving, rejecting or dismissing stamps it before it leaves the list.
- Motion: one easing curve, `cubic-bezier(0.22, 1, 0.36, 1)`, and nothing loops except loading states. All of it is off under `prefers-reduced-motion`.
