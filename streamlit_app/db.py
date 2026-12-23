"""Supabase (Postgres) access layer for the Streamlit frontend.

Connects server-side through SQLAlchemy using the connection string in
.streamlit/secrets.toml ([connections.supabase] url = ...). Because the
connection uses the postgres/service credentials it bypasses RLS, so the
service credentials must never reach the browser - keep them in secrets.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

import pandas as pd
import streamlit as st
from sqlalchemy import text


DEFAULT_CONN = "supabase"


def project_list() -> dict:
    """{display name: connection name} from secrets `[projects]`.
    Empty -> single-project deployment (everything uses `supabase`)."""
    try:
        return {str(k): str(v) for k, v in dict(st.secrets.get("projects", {})).items()}
    except Exception:
        return {}


def _conn_name() -> str:
    return st.session_state.get("conn_name", DEFAULT_CONN)


@st.cache_resource
def _conn_for(name: str):
    # Streamlit's SQLConnection: pools, reconnects, reads [connections.<name>].
    return st.connection(name, type="sql")


def _conn():
    return _conn_for(_conn_name())


def query(sql: str, params: dict | None = None, ttl: int = 60) -> pd.DataFrame:
    """Read query -> DataFrame (cached for `ttl` seconds)."""
    return _conn().query(sql, params=params or {}, ttl=ttl)


def engine():
    """Raw SQLAlchemy engine, for bulk loads / DDL."""
    return _conn().engine


def execute(sql: str, params: dict | None = None) -> None:
    """Write query (INSERT/UPDATE/DELETE), committed."""
    with _conn().session as s:
        s.execute(text(sql), params or {})
        s.commit()


def execute_many(sql: str, param_list: list[dict]) -> None:
    """Run the same write once per param dict, all in one transaction."""
    with _conn().session as s:
        for p in param_list:
            s.execute(text(sql), p)
        s.commit()


def write(sql: str, params: dict | None = None) -> int:
    """Write query; returns the number of rows affected."""
    with _conn().session as s:
        r = s.execute(text(sql), params or {})
        s.commit()
        return r.rowcount


def transaction(steps: list[tuple[str, dict]]) -> list[int]:
    """Run several writes in ONE transaction. Returns each step's rowcount.
    Any error rolls the whole thing back and propagates (e.g. a unique
    constraint -> sqlalchemy.exc.IntegrityError)."""
    out: list[int] = []
    with _conn().session as s:
        for sql, p in steps:
            out.append(s.execute(text(sql), p or {}).rowcount)
        s.commit()
    return out


# ------------------------------------------------------------------ auth
PW_ITER = 300_000
PW_MIN_LEN = 8
LOGIN_MAX_FAILS = 5       # wrong passwords ...
LOGIN_LOCK_MIN = 15       # ... inside this window lock that username


def hash_password(password: str) -> str:
    """Salted PBKDF2-SHA256, stdlib only: pbkdf2$<iterations>$<salt>$<hash>."""
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PW_ITER)
    return f"pbkdf2${PW_ITER}${salt}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, it, salt, want = str(stored).split("$")
        got = hashlib.pbkdf2_hmac("sha256", str(password).encode(),
                                  bytes.fromhex(salt), int(it)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(got, want)


# Two-step move away from plain-text passwords, so this version can be rolled
# back without locking anyone out:
#   1. (now) each sign-in stores a hash in user_password_hashes; the old value in
#      user_credentials.password is left alone and still decides.
#   2. (later, once everyone has signed in) that value is replaced by
#      HASHED + the hash row's ref. From then on only the hash decides.
# New passwords set on the Users page go straight to step 2. `ref` is random,
# because the old version would accept whatever stands in the password column.
# A separate table, not a new column: ALTER TABLE waits for every connection
# that has read user_credentials, CREATE TABLE doesn't.
HASHED = "hashed:"

_LOGIN_DDL = (
    """CREATE TABLE IF NOT EXISTS public.user_password_hashes (
         username text primary key,
         ref text not null,
         hash text not null,
         updated_at timestamptz not null default now())""",
    "ALTER TABLE public.user_password_hashes ENABLE ROW LEVEL SECURITY",
    """CREATE TABLE IF NOT EXISTS public.login_fails (
         username text not null,
         failed_at timestamptz not null default now())""",
    "CREATE INDEX IF NOT EXISTS idx_login_fails ON public.login_fails (username, failed_at)",
    "ALTER TABLE public.login_fails ENABLE ROW LEVEL SECURITY",
)


@st.cache_resource
def ensure_login_schema(conn_name: str) -> bool:
    """Once per connected project. Raises if it can't, so a failure isn't cached."""
    there = text("SELECT to_regclass('public.user_password_hashes') IS NOT NULL "
                 "AND to_regclass('public.login_fails') IS NOT NULL")
    with _conn().session as s:
        if s.execute(there).scalar():
            return True
        # Two people opening the app at once: only the first creates the tables.
        # The second must look again once it's let in - running the ALTERs on
        # tables already in use would wait on their readers.
        s.execute(text("SELECT pg_advisory_xact_lock(756001)"))
        if not s.execute(there).scalar():
            for stmt in _LOGIN_DDL:
                s.execute(text(stmt))
        s.commit()
    return True


def _rows(sql: str, params: dict) -> list:
    """Read for the sign-in path. Unlike query(), it hands its connection back
    at once, so it never leaves an open transaction holding a table."""
    with _conn().session as s:
        return list(s.execute(text(sql), params).mappings())


def _save_hash(s, username: str, password: str) -> str:
    """Store the hash inside the caller's transaction; returns its ref."""
    ref = secrets.token_hex(24)
    s.execute(text(
        """INSERT INTO user_password_hashes (username, ref, hash) VALUES (:u, :r, :h)
           ON CONFLICT (username) DO UPDATE
             SET ref = EXCLUDED.ref, hash = EXCLUDED.hash, updated_at = now()"""),
        {"u": username, "r": ref, "h": hash_password(password)})
    return ref


def login_lock_left(username: str) -> int:
    """Minutes this username stays locked (0 = not locked). Kept in the
    database: a per-session counter would reset with every new browser tab."""
    ensure_login_schema(_conn_name())
    r = _rows(
        f"""SELECT count(*) AS n,
                   ceil(extract(epoch FROM max(failed_at)
                        + interval '{LOGIN_LOCK_MIN} minutes' - now()) / 60) AS left_min
              FROM login_fails
             WHERE username = :u
               AND failed_at > now() - interval '{LOGIN_LOCK_MIN} minutes'""",
        {"u": username[:80]},
    )[0]
    return max(1, int(r["left_min"])) if int(r["n"]) >= LOGIN_MAX_FAILS else 0


def check_login(username: str, password: str) -> str | None:
    """Return the permission string on success, else None."""
    ensure_login_schema(_conn_name())
    found = _rows(
        """SELECT c.password, c.permission, coalesce(h.ref,'') AS ref, coalesce(h.hash,'') AS hash
             FROM user_credentials c LEFT JOIN user_password_hashes h USING (username)
            WHERE c.username = :u""",
        {"u": username},
    )
    ok = False
    if found and password:
        row = found[0]
        stored = str(row["password"])
        if stored.startswith(HASHED):
            ok = stored == HASHED + row["ref"] and verify_password(password, row["hash"])
        else:
            ok = hmac.compare_digest(stored.encode(), str(password).encode())
            if ok and not verify_password(password, row["hash"]):
                with _conn().session as s:
                    _save_hash(s, username, password)
                    s.commit()
    if not ok:
        execute("INSERT INTO login_fails (username) VALUES (:u)", {"u": username[:80]})
        execute("DELETE FROM login_fails WHERE failed_at < now() - interval '1 day'")
        return None
    execute("DELETE FROM login_fails WHERE username = :u", {"u": username[:80]})
    return found[0]["permission"]


def set_password(username: str, password: str, permission: str) -> None:
    """Add a user, or give one a new password. Also lifts a sign-in lock."""
    ensure_login_schema(_conn_name())
    with _conn().session as s:
        ref = _save_hash(s, username, password)
        s.execute(text(
            """INSERT INTO user_credentials (username, password, permission)
               VALUES (:u, :p, :perm)
               ON CONFLICT (username) DO UPDATE
                 SET password = EXCLUDED.password, permission = EXCLUDED.permission"""),
            {"u": username, "p": HASHED + ref, "perm": permission})
        s.execute(text("DELETE FROM login_fails WHERE username = :u"), {"u": username[:80]})
        s.commit()


def delete_user(username: str) -> None:
    ensure_login_schema(_conn_name())
    transaction([("DELETE FROM user_credentials WHERE username = :u", {"u": username}),
                 ("DELETE FROM user_password_hashes WHERE username = :u", {"u": username})])


def log_login(username: str) -> None:
    execute("INSERT INTO user_log (username) VALUES (:u)", {"u": username})


# ------------------------------------------------------------ settings
_SETTINGS_DDL = """
CREATE TABLE IF NOT EXISTS project_settings (
    key        text PRIMARY KEY,
    value      text,
    updated_at timestamptz NOT NULL DEFAULT now()
)
"""


def get_settings() -> dict:
    try:
        df = query("SELECT key, value FROM project_settings", ttl=0)
        return dict(zip(df["key"], df["value"]))
    except Exception:
        return {}


def set_settings(values: dict) -> None:
    with _conn().session as s:
        s.execute(text(_SETTINGS_DDL))
        # ALTER TABLE takes an ACCESS EXCLUSIVE lock, which queues behind every
        # pooled connection that has read project_settings and then trips the
        # statement timeout (QueryCanceled). RLS is normally on already, so
        # only run it when it isn't.
        rls_on = s.execute(text(
            "SELECT relrowsecurity FROM pg_class "
            "WHERE oid = 'public.project_settings'::regclass")).scalar()
        if not rls_on:
            s.execute(text("ALTER TABLE project_settings ENABLE ROW LEVEL SECURITY"))
        for k, v in values.items():
            s.execute(
                text("""INSERT INTO project_settings (key, value) VALUES (:k, :v)
                        ON CONFLICT (key) DO UPDATE
                          SET value = EXCLUDED.value, updated_at = now()"""),
                {"k": k, "v": None if v is None else str(v)},
            )
        s.commit()
