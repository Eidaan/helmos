# Deploying the demo on Vercel

Helmos runs on Vercel's free plan as two projects from this one repository, plus a free
Neon Postgres from the Vercel Marketplace:

- **helmos-api**: the FastAPI backend as one Python function (`api/index.py`, config in
  the root `vercel.json`). On its first request it migrates the database, sets up a role
  that row level security applies to, and seeds the demo company. That first request takes
  a minute or so; later ones are quick.
- **helmos**: the Next.js web app (root directory `web`). It proxies `/api/*` to the API
  project, so the browser only ever talks to one address.

Agents run without any LLM key, using the built-in planner. Nothing here costs money on
the free plans. The demo company is shared by everyone who opens the link, and its data is
entirely made up. It is wiped and seeded again on the first visit of each day (UTC), so its
dates stay current and what visitors approved the day before is gone.

## 1. The API project

1. In Vercel, **Add New > Project**, pick the `helmos` GitHub repository, and name the
   project `helmos-api`.
2. Leave **Root Directory** as the repository root and **Framework Preset** as `Other`.
   Don't deploy yet: open **Environment Variables** and add:

   | Name | Value |
   | --- | --- |
   | `HELMOS_ENV` | `prod` |
   | `HELMOS_AUTO_BOOTSTRAP` | `true` |
   | `HELMOS_DEMO_MODE` | `true` |
   | `HELMOS_DB_APP_ROLE` | `helmos_app` |
   | `HELMOS_ALLOW_SIGNUP` | `true` to let anyone create a company, `false` to keep only the demo |

   The key that signs sign-in tokens is made on the first start and kept in the database,
   so there is no secret to type. To set your own instead, add `HELMOS_SECRET_KEY` (at
   least 32 random characters). To have the daily agent run, add `CRON_SECRET` (any long
   random string); without it that endpoint stays off.

3. Click **Deploy**. This first deployment can't reach a database yet; that's expected.
4. In the project, open **Storage > Create Database > Neon (Serverless Postgres)**, keep
   the free plan, pick **Singapore** (the API functions run in `sin1`, set in
   `vercel.json`, so keep the database next to them), and
   connect it to `helmos-api` for the **Production** environment only (untick Preview and
   Development). Vercel adds `DATABASE_URL` and the related variables itself.
5. **Deployments > the latest one > Redeploy.** Note the address, for example
   `https://helmos-api.vercel.app`. Opening `https://helmos-api.vercel.app/api/auth/providers`
   should show `{"password":true,...}` after the first visit has finished seeding.

### Previews never touch the live database

Vercel can build every branch. A branch may hold a newer database migration, so such a build
must not open the live database. Three things see to that:

- The code: outside Vercel's Production environment, Helmos ignores `DATABASE_URL` and the
  other database variables. Without a database of its own, a preview answers 503 to everything
  but `/api/health`. To give previews a database, set `HELMOS_PREVIEW_DATABASE_URL` for the
  Preview environment.
- `vercel.json` turns off builds for `claude/*` branches of the API project.
- The setting in step 1.4. If the database was connected for all environments, change it:
  **helmos-api > Storage > the database > Projects > helmos-api > Manage > Environments**, leave
  only Production ticked. Vercel moves these labels now and then; what matters is that the
  database's variables are not offered to Preview.

Branches cut before this change don't have the guard, so the setting is still worth fixing.

## 2. The web project

1. **Add New > Project**, the same `helmos` repository, named `helmos`.
2. Set **Root Directory** to `web`. The framework is detected as Next.js.
3. Add one environment variable before deploying:

   | Name | Value |
   | --- | --- |
   | `HELMOS_API_ORIGIN` | the API address from step 1.5, for example `https://helmos-api.vercel.app` |

4. **Deploy.** Note this address too, for example `https://helmos.vercel.app`. This is the
   link to open and share.

## 3. Point the API back at the web app

In `helmos-api` > **Settings > Environment Variables**, add `HELMOS_PUBLIC_URL` with the
web address from step 2.4 (no trailing slash), then redeploy `helmos-api`. Sign-in links,
password reset links and the Google return address are built from it.

Open the web address: the landing page, then **Try the demo** signs you in as the finance
head of the demo company.

## Sign in with Google (optional)

1. In [Google Cloud Console](https://console.cloud.google.com/), create or pick a project,
   then **APIs & Services > OAuth consent screen**: choose **External**, fill in the app
   name (Helmos), your email as support and developer contact, and save. Add your own
   Google address under **Test users** while the app is in testing.
2. **APIs & Services > Credentials > Create credentials > OAuth client ID**, type
   **Web application**.
   - **Authorised JavaScript origins**: the web address, for example `https://helmos.vercel.app`
   - **Authorised redirect URIs**: the web address followed by `/api/auth/google/callback`,
     for example `https://helmos.vercel.app/api/auth/google/callback`
3. Copy the client ID and client secret into `helmos-api` as `HELMOS_GOOGLE_CLIENT_ID` and
   `HELMOS_GOOGLE_CLIENT_SECRET`, and redeploy `helmos-api`. The "Continue with Google"
   button appears only once both are set.

Google signs in people whose Google address already has a Helmos account; with sign-up on,
a new address goes to the sign-up page with the name and email filled in.

## Password reset emails (optional)

Without email set up, the forgot-password page tells people to ask their administrator.
To send reset links, create a free [Resend](https://resend.com) API key and add
`HELMOS_RESEND_API_KEY` (and `HELMOS_MAIL_FROM`, such as `Helmos <noreply@your-domain>`,
once you have verified a domain there) to `helmos-api`.

## What runs on a schedule

`vercel.json` asks Vercel to call `/api/cron/agents` once a day (08:00 IST; the free plan
allows one run a day). It runs every scheduled agent for every company within its limits;
agents only propose work to the Inbox, and never move money.

## All API settings

| Name | Meaning | Default |
| --- | --- | --- |
| `HELMOS_DATABASE_URL` | Database URL; overrides the Neon variables | `DATABASE_URL_UNPOOLED`, then `POSTGRES_URL_NON_POOLING`, `DATABASE_URL`, `POSTGRES_URL` |
| `HELMOS_PREVIEW_DATABASE_URL` | The only database a Vercel preview build may use | unset (previews answer 503) |
| `HELMOS_SECRET_KEY` | Key that signs sign-in tokens | made on first start and kept in the database |
| `HELMOS_DB_APP_ROLE` | Role without BYPASSRLS that every request switches to | unset |
| `HELMOS_AUTO_BOOTSTRAP` | Migrate, set up the role and seed on the first request | `false` |
| `HELMOS_DEMO_MODE` | Seed the demo company and show "Try the demo" | `false` |
| `HELMOS_ALLOW_SIGNUP` | Let anyone create a company | `false` |
| `HELMOS_PUBLIC_URL` | Where the web app is served | `https://` + Vercel's production address |
| `HELMOS_GOOGLE_CLIENT_ID`, `HELMOS_GOOGLE_CLIENT_SECRET` | Google sign-in | unset |
| `HELMOS_RESEND_API_KEY`, `HELMOS_MAIL_FROM` | Reset emails | unset |
| `CRON_SECRET` | Token for the daily agent run | unset (endpoint off) |
| `HELMOS_LLM_BASE_URL`, `HELMOS_LLM_API_KEY`, `HELMOS_LLM_MODEL` | Optional OpenAI-compatible model for the agents | unset (built-in planner) |

## If something goes wrong

- **The web app says it can't reach the server**: check `HELMOS_API_ORIGIN` on the web
  project, then redeploy it (the proxy is fixed at build time).
- **The API returns 503 on the first visit**: the database wasn't connected or the
  first-run setup failed. **helmos-api > Logs** shows a line starting `bootstrap`; fix the
  cause and reload, the setup retries.
- **Google says the redirect URI doesn't match**: the redirect URI in Google must be
  exactly the web address plus `/api/auth/google/callback`, and `HELMOS_PUBLIC_URL` must be
  that same web address.

## On one server instead (AWS Lightsail, Ubuntu 24.04 or Amazon Linux 2023)

`deploy/lightsail/` runs the whole app on one machine: Postgres, the API, the web app and
Caddy, which serves both on one address. A 4 GB instance is enough.

1. Create the instance (Ubuntu 24.04 or Amazon Linux 2023), attach a static IP before you run the setup, and in **Networking** keep port 80
   open and add 443.
2. Open the browser SSH window and run:

   ```
   sudo dnf install -y git        # Amazon Linux only; Ubuntu already has git
   git clone https://github.com/Eidaan/helmos.git
   sudo bash helmos/deploy/lightsail/setup.sh
   ```

   It installs Docker, makes the database passwords and the token key on the server (in
   `deploy/lightsail/.env`, which never leaves it), builds and starts everything, and prints
   the address, `http://<static IP>`.
3. For HTTPS, point a DNS `A` record for a name such as `helmos.example.com` at the static IP,
   then run `sudo bash helmos/deploy/lightsail/setup.sh helmos.example.com`. Caddy gets the
   certificate itself.

Two cron jobs come with it: `helmos daily` at 08:00 IST (refreshes the demo company and runs
the scheduled agents, so no `CRON_SECRET` is needed) and a database backup at 02:30 IST into
`/var/backups/helmos`, kept for 14 days. Update with
`sudo bash helmos/deploy/lightsail/update.sh`.
