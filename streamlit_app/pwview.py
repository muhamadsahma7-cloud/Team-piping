"""Lets an admin read a user's password on the Users page, at the owner's request.

Signing in never uses this: signin.py checks a salted hash, and a hash can't be
turned back into the password. So a second copy is kept here, encrypted. The key is
made from the database password in the app's Secrets and is never stored, so the
tables or a backup on their own don't give a password away. Whoever has both the
database and the app's Secrets can read them all.

A copy counts only for the password it was made with: it carries the username and the
`ref` of the matching hash, inside the encryption. A changed password therefore never
shows its old value. If the database password itself is changed, the copies can no
longer be read: signing in is not affected, the admin sets new passwords to see them.

Never put a password in an SQL parameter, a log line or an error message: only its
hash or its encrypted copy leaves this module, apart from what reveal() returns.
"""

from __future__ import annotations

import base64
import hashlib
import json

import streamlit as st
from sqlalchemy import text

import db
import signin


class Unavailable(Exception):
    """No key or no encryption library: passwords stay hidden, nothing is changed."""


_DDL = (
    """CREATE TABLE IF NOT EXISTS public.user_password_views (
         username   text primary key,
         ref        text not null,
         sealed     text not null,
         updated_at timestamptz not null default now())""",
    "ALTER TABLE public.user_password_views ENABLE ROW LEVEL SECURITY",
)


@st.cache_resource(show_spinner=False)
def _box(conn_name: str):
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise Unavailable("the encryption library isn't installed") from exc
    secret = db._conn_for(conn_name).engine.url.password
    if not secret:
        raise Unavailable("the database connection has no password to make a key from")
    key = hashlib.pbkdf2_hmac("sha256", str(secret).encode(), b"team-piping/password-view/v1",
                              600_000)
    return Fernet(base64.urlsafe_b64encode(key))


@st.cache_resource(show_spinner=False)
def _ensure(conn_name: str) -> bool:
    signin.ensure_login_schema(conn_name)
    with db._conn().session as s:
        if not s.execute(text("SELECT to_regclass('public.user_password_views') "
                              "IS NOT NULL")).scalar():
            s.execute(text("SELECT pg_advisory_xact_lock(756004)"))
            for stmt in _DDL:
                s.execute(text(stmt))
            s.commit()
    return True


def _ready():
    box = _box(db._conn_name())
    _ensure(db._conn_name())
    return box


def _put(s, box, username: str, ref: str, password: str) -> None:
    sealed = box.encrypt(json.dumps({"u": username, "r": ref, "p": password}).encode()).decode()
    if _open(box, sealed, username, ref) != password:
        raise Unavailable("the encrypted copy didn't read back")
    s.execute(text("""INSERT INTO public.user_password_views (username, ref, sealed)
                      VALUES (:u, :r, :s) ON CONFLICT (username) DO UPDATE
                        SET ref = EXCLUDED.ref, sealed = EXCLUDED.sealed, updated_at = now()"""),
              {"u": username, "r": ref, "s": sealed})


def _open(box, sealed: str, username: str, ref: str) -> str | None:
    from cryptography.fernet import InvalidToken
    try:
        d = json.loads(box.decrypt(sealed.encode()))
    except (InvalidToken, ValueError):
        return None
    return d["p"] if (d.get("u"), d.get("r")) == (username, ref) else None


def keep(username: str, password: str) -> None:
    """Right after signin.set_password: the readable copy of that new password."""
    box = _ready()
    with db._conn().session as s:
        row = s.execute(text("SELECT ref, hash FROM user_password_hashes WHERE username = :u"),
                        {"u": username}).first()
        if row and signin.verify_password(password, row.hash):
            _put(s, box, username, row.ref, password)
            s.commit()


def lock_old() -> int:
    """Passwords from before 24 Dec 2026 still stand as plain text. Give each one its
    hash and its encrypted copy, then take the plain text out - all of them or none.
    Returns how many. The passwords themselves don't change."""
    box = _ready()
    with db._conn().session as s:
        old = s.execute(text(
            "SELECT username, password FROM user_credentials "
            "WHERE left(password, :n) <> :h ORDER BY username FOR UPDATE"),
            {"n": len(signin.HASHED), "h": signin.HASHED}).all()
        for u, p in old:
            row = s.execute(text("SELECT ref, hash FROM user_password_hashes "
                                 "WHERE username = :u FOR UPDATE"), {"u": u}).first()
            ref = (row.ref if row and signin.verify_password(p, row.hash)
                   else signin._save_hash(s, u, p))
            _put(s, box, u, ref, p)
            # the plain text goes only once both copies are proven, or nobody could sign in
            now = s.execute(text("SELECT ref, hash FROM user_password_hashes "
                                 "WHERE username = :u"), {"u": u}).one()
            if now.ref != ref or not signin.verify_password(p, now.hash):
                raise Unavailable("a stored hash didn't match")
            s.execute(text("UPDATE user_credentials SET password = :p WHERE username = :u"),
                      {"p": signin.HASHED + ref, "u": u})
        s.commit()
    return len(old)


def readable() -> set[str]:
    """Usernames whose current password has a copy (nothing is decrypted here)."""
    _ready()
    with db._conn().session as s:
        return set(s.execute(text(
            "SELECT c.username FROM user_credentials c "
            "JOIN user_password_views v ON v.username = c.username "
            "AND c.password = :h || v.ref"), {"h": signin.HASHED}).scalars())


def reveal(username: str, asked_by: str) -> str | None:
    """The password, or None when there is no copy of the current one. `asked_by` must
    be an admin in the database at this moment, not only when they signed in."""
    box = _ready()
    with db._conn().session as s:
        if s.execute(text("SELECT permission FROM user_credentials WHERE username = :u"),
                     {"u": asked_by}).scalar() != "all":
            raise PermissionError("admin only")
        row = s.execute(text(
            "SELECT v.ref, v.sealed FROM user_credentials c "
            "JOIN user_password_views v ON v.username = c.username AND c.password = :h || v.ref "
            "WHERE c.username = :u"), {"u": username, "h": signin.HASHED}).first()
    return _open(box, row.sealed, username, row.ref) if row else None


def drop(username: str) -> None:
    _ensure(db._conn_name())
    db.execute("DELETE FROM public.user_password_views WHERE username = :u", {"u": username})
