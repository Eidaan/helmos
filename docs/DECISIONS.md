# Decisions

Two lists: what only the owner can decide, and the simple choices made along the way. Newest phase first.

## Waiting for you

Each has a suggested answer. Say "go with your picks", or change any of them. Prices are estimates to confirm before anything is bought.

| # | Question | Options | My pick and why | Needed before |
| ---: | --- | --- | --- | --- |
| 1 | Where do real companies live? The demo server runs on limited AWS credits. | **A.** A second Lightsail server for real companies, demo stays apart. About $24 a month at today's size. **B.** Put both on the current server. **C.** Vercel and Neon on paid plans. | **A.** Real books never share a machine with a public demo. Nothing is bought until you say so, and Phase 1 can be built and tested without it. | First real company |
| 2 | Where do backups go, and how much work may be lost at worst? | **A.** AWS S3 in Mumbai, encrypted, once a day and before every update: up to one day lost. **B.** The same, every hour. **C.** Another provider. | **A** to start, then **B** before a real company goes live. It costs little and you already use AWS. | Phase 1, to test it for real |
| 3 | One-person companies: who approves when there is nobody else? Today they get stuck. | **A.** The owner may approve their own request after a clear warning, and it is logged. **B.** A second person is always required. | **A**, only while the company has one user. Supplier bank changes also wait 24 hours. As soon as a second person joins, the two-person rule applies. | Phase 2 |
| 4 | Which kind of company goes first, and who will try it? | Trading, retail, manufacturing or services | **Trading.** It is the deepest part today and touches sales, stock, purchase and GST. Please also think of one real trader who would run it beside their old system for a month. | Phase 3 |
| 5 | How much must be ready before that first company? | **A.** Everything in the brief. **B.** Phases 1 to 3, then only the trading parts of 4 and 5. Manufacturing, projects, deeper payroll and AI come after the trial. | **B.** Real use will show what matters. Nothing is dropped, only moved. Anything left out for good still needs your yes. | Phase 4 |
| 6 | Who sends the emails? | **A.** Resend, already in the code, from an address on your domain, with replies going to the company using Helmos. **B.** Amazon SES. **C.** Each company connects its own mailbox. | **A** now, **C** later. You would open the account and add the DNS records. Until then the app will say that email is not set up. | Phase 2, to send for real |
| 7 | Who is the chartered accountant, and when do they start? | Before Phase 5, or at the end | **Before Phase 5.** Late changes to tax rules are costly. The list for them is in ROADMAP.md. | Phase 5 |
| 8 | Government e-invoice and e-way bill: when live? | **A.** For the first company, Helmos makes the file and a person uploads it to the government portal. **B.** Go live through a paid provider (a GSP) from the start. | **A.** No fee or contract, and it shows whether the data is right. Until live, the practice number will be hidden for real companies. | Phase 5 |

## Made in Phase 1

| Decision | Why |
| --- | --- |
| Encrypt bank numbers, PAN, UAN and ESIC in the app, not with a database add-on | It works the same on Lightsail, Neon and a laptop, and a copied database is useless without the key. |
| Loosening a rule that guards payments or access needs a finance head too | Otherwise one admin could remove the check that stops payment fraud. Making a rule stricter needs nobody. |
| The job queue is a table in Postgres | A job and the change that asked for it are saved together, and there is nothing new to run or back up. |
| Errors are tracked in Helmos's own database, with alerts by webhook or email | No outside service sees them, and nobody has to open another account. |
| Backups hold the server's keys, encrypted with a recovery key that you keep | A database without its keys would come back with unreadable bank numbers. |
| The server's access key can add and read backups, but not delete them | Someone who gets into the server cannot wipe the backups. The bucket itself removes old ones. |
| One backup a day and one before each update (option A of question 2) | You had not answered yet, and it costs the least. The bucket is a setting, so another provider works too. |
| The server asks GitHub for new versions; GitHub cannot reach the server | No key that opens the server is stored anywhere else. |
| Automatic updates are off until you turn them on, and wait for CI | With them on, putting something on `main` puts it live on AWS too. |
| An update that fails puts back both the old version and a copy of the database | Going back to old code with a half-changed database is worse than being down for a minute. |
| A server is a demo or a company from its first setup, with no default | Practice data and real books must never meet. |
| The security scan does not stop an update | A hole found today in a package must not keep a fix from reaching the server. |
| Going live needs everybody to sign in once more | Old sign-ins sat where a script on the page could read them, so they are not carried over. |

## Made in Phase 0

| Decision | Why |
| --- | --- |
| Audit one fixed commit, `1c36f94` | Another branch was moving at the same time. One commit makes every line number checkable. |
| Split the brief into 317 items | "Attendance and shifts" is two features. One row each stops a half-built pair from reading as Done. |
| When unsure, take the lower status | A wrong Done would hide work. A receipt that cannot be reversed is Partial, even though recording one works. |
| Count common gaps once | No list has pages and no document prints. These sit in section 4.0 instead of being repeated in every row. |
| Sandbox is never Done | E-invoice and e-way bill stay Partial until a live connection has been tested. |
| Documents only | You asked for Phase 0 only. The bugs found are listed, not fixed. |
| The gaps are listed openly | The repository is public. Both live copies hold made-up demo data, and the code already shows the same gaps. Phase 1 should be done before any real data goes in. |

## Standing choices for the next phases

These follow from the rules in the brief, so they need no answer.

| Choice | Follows from |
| --- | --- |
| Posting, sending and paying will always need a person, even if an admin raises an agent's level. Defaults stay as they are. | "A person approves anything that posts, sends, pays, deletes" |
| Background jobs will use a table in Postgres, not a new service. | Extend what exists; one less thing to run and back up |
| Browser printing is not enough: PDFs are made on the server, so the same file can be emailed and stored. | Email with the PDF attached |
| Sign-in moves from localStorage to an HttpOnly cookie in Phase 1, together with sessions that can be revoked. | Section 7, security |
| Tax rates and limits get a from-date and a source link. Old documents keep the rate of their date. | Section 4.7 |
| New tables get forced row-level security, and one test checks every table. | Section 2 |
