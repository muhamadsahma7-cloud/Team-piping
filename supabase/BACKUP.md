# Off-site database backup

Every night at **02:30 Malaysia time**, GitHub Actions runs
[`.github/workflows/db-backup.yml`](../.github/workflows/db-backup.yml). The job
dumps the app's data, encrypts it, and keeps it on GitHub for **30 days**, away
from Supabase. If the Supabase project is lost, paused for good, or wiped by
mistake, you can still restore the data.

- **What's included:** everything in the `public` schema (the first project and
  everybody's sign-ins) and in every `proj_...` schema (one for each project added
  on the app's **Projects** page). That covers spools,
  manpower, BOM and inventory, users, the edit and sign-in logs, field workers
  and scans, QC WCS documents, ISO drawings, settings, and the
  `backup_spools_*` snapshots.
- **How it's protected:** the file is encrypted with AES-256 using your
  passphrase. This repository is **public**, so anyone signed in to GitHub can
  download the backup files. Without the passphrase they can't open them. The
  job only ever uploads the encrypted file and prints nothing about the data.

## One-time setup

In the repo on GitHub, go to **Settings → Secrets and variables → Actions → New
repository secret** and add these two secrets:

| Secret | Value |
|---|---|
| `DATABASE_URL` | The app's Postgres URL: the `url` under `[connections.supabase]` in the Streamlit Cloud app's **Secrets**. It's the session-pooler URL, with `%40` in place of an `@` in the password. |
| `BACKUP_PASSPHRASE` | A long passphrase of at least 16 characters, e.g. four or five random words. **Save it in a password manager.** If you lose it, the backups can't be opened, and nobody can recover it. |

Then go to **Actions → Nightly database backup → Run workflow** to take the first
backup straight away. It should finish green in about a minute.

## Getting a backup

Go to **Actions → Nightly database backup**, open a run, and download the artifact
under **Artifacts** (`team-piping-backup-<n>`). The download is a `.zip` holding
`team_piping_<date>_<time>.dump.gpg`.

## Restoring

You need `gpg` and `pg_restore`:
- `gpg` comes with Git for Windows (in Git Bash).
- `pg_restore` comes with PostgreSQL. Install version 17 or newer from
  postgresql.org; the *Command Line Tools* component is enough.

1. **Decrypt the file.** It asks for the passphrase.

   ```bash
   gpg -o team_piping.dump -d team_piping_<date>_<time>.dump.gpg
   ```

2. **Restore everything into a new or empty Supabase project.** Use that
   project's session-pooler URL:

   ```bash
   pg_restore --no-owner --no-privileges -d "postgresql://postgres.<ref>:<password>@aws-…pooler.supabase.com:5432/postgres" team_piping.dump
   ```

   You'll see one error, `schema "public" already exists`. It's harmless:
   Supabase projects already have that schema, and every table and row is still
   restored. Then point the Streamlit app's Secrets at the new project.

3. **Or restore just one table into the live project.** This example restores
   `spools`:
   - First take an in-database snapshot on **Data admin**, so you can undo.
   - Empty the table and load the backup's rows. For another project, write its
     schema (`proj_...`) in place of `public`, both times:

     ```bash
     psql "<live URL>" -c "DELETE FROM public.spools"
     pg_restore --data-only --no-owner -n public -t spools -d "<live URL>" team_piping.dump
     ```

## Things to know

- **GitHub turns off scheduled jobs in a public repo after 60 days with no
  commits.** If you stop pushing changes for two months, GitHub emails you and
  the backups stop. To restart them, go to **Actions → Nightly database backup →
  Enable workflow**, or push any commit.
- **The nightly run counts as database activity**, which also keeps a
  free-tier Supabase project from being paused for inactivity.
- **Supabase's own daily backups** (dashboard → Database → Backups) are still
  there. This backup is the copy kept outside Supabase.
- **To keep a backup longer than 30 days**, download it and store the `.gpg`
  file somewhere safe. It stays encrypted.
