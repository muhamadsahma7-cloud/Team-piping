"""Sign-in: password check, hashes, and the lock after repeated wrong tries.

Kept out of db.py on purpose. A push updates the files under the running app,
which re-reads app.py but can keep the db module it already loaded - app.py
then calls functions the old db doesn't have and nobody can sign in. A module
that has never been loaded is always read fresh. If you change this file or
db.py later, reboot the app afterwards (Streamlit Cloud: Manage app > Reboot).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

import streamlit as st
from sqlalchemy import text

import db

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
    with db._conn().session as s:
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
    with db._conn().session as s:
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
    ensure_login_schema(db._conn_name())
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
    ensure_login_schema(db._conn_name())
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
                with db._conn().session as s:
                    _save_hash(s, username, password)
                    s.commit()
    if not ok:
        db.execute("INSERT INTO login_fails (username) VALUES (:u)", {"u": username[:80]})
        db.execute("DELETE FROM login_fails WHERE failed_at < now() - interval '1 day'")
        return None
    db.execute("DELETE FROM login_fails WHERE username = :u", {"u": username[:80]})
    return found[0]["permission"]


def set_password(username: str, password: str, permission: str) -> None:
    """Add a user, or give one a new password. Also lifts a sign-in lock."""
    ensure_login_schema(db._conn_name())
    with db._conn().session as s:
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
    ensure_login_schema(db._conn_name())
    db.transaction([("DELETE FROM user_credentials WHERE username = :u", {"u": username}),
                 ("DELETE FROM user_password_hashes WHERE username = :u", {"u": username})])
