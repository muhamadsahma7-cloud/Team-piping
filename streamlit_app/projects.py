"""One app, many projects: a separate set of tables for each project.

All projects live in the one Supabase database the app already uses. The first
project keeps its tables in the `public` schema, untouched. Every project added
later gets a schema of its own (proj_...) holding the same tables, so its joints,
work orders, drawings, plan and reports can't mix with another project's. Sign-ins
are shared and stay in `public`, together with the list of projects and of who may
open which one.

app.py imports this module as `db`: same functions as db.py, pointed at the project
the user has open. Anything about users goes through `login` (db.py itself). Kept
out of db.py on purpose, like signin.py: a push re-reads app.py but can keep the db
module that is already loaded, while a module it has never loaded is read fresh.

How a query finds its project: at the start of every transaction the connection is
told to look in that project's schema and nowhere else (SET LOCAL, so it ends with
the transaction and can't leak to the next user of a pooled connection). A table
missing from a project is therefore an error, never the first project's table - and
SQL in app.py must not write `public.` in front of a project table.
"""

from __future__ import annotations

import json
import re

import pandas as pd
import streamlit as st
from sqlalchemy import event, text
from streamlit.connections import SQLConnection

import db as login

DEFAULT_CONN = login.DEFAULT_CONN
project_list = login.project_list          # databases named in Secrets, if any
FIRST = "public"                           # the first project's schema
PREFIX = "proj_"                           # every other project's (see scripts/backup_db.sh)
_SCHEMA_RE = re.compile(r"^(public|proj_[a-z0-9_]{1,50})$")

# what a project owns. Sign-in tables are not here: they are shared.
TABLES = (
    "spools", "iso_drawings", "bom", "inventory", "manpower_reports", "daily_concerns",
    "qc_wcs_docs", "field_workers", "field_updates", "field_pin_fails", "edit_log",
    "project_settings",
)
# plan habits that carry over to a new project; its dates and figures don't
_COPY_SETTINGS = ("rest", "holidays", "weld_lag", "app_url")


# ------------------------------------------------------------ connection
class _ProjectConnection(SQLConnection):
    """The app's own connection pool, reading and writing one project's schema."""

    def _connect(self, base: str, schema: str, **kwargs):        # noqa: D102
        if not _SCHEMA_RE.match(schema):
            raise ValueError("not a project schema")
        eng = login._conn_for(base).engine.execution_options(tp_schema=schema)

        @event.listens_for(eng, "begin")
        def _use_schema(conn):
            with conn.connection.cursor() as cur:
                cur.execute(f'SET LOCAL search_path TO "{schema}"')

        return eng


@st.cache_resource
def _project_conn(base: str, schema: str):
    return st.connection(f"{base}__{schema}", type=_ProjectConnection, base=base, schema=schema)


def conn_for(base: str, schema: str):
    return login._conn_for(base) if schema == FIRST else _project_conn(base, schema)


def schema_now() -> str:
    return st.session_state.get("tp_schema", FIRST)


def _conn():
    return conn_for(login._conn_name(), schema_now())


def _conn_name() -> str:
    """Names the open project; every cache in app.py is keyed by it."""
    s = schema_now()
    return login._conn_name() + ("" if s == FIRST else f"/{s}")


# ------------------------------------------- same functions as db.py
def query(sql: str, params: dict | None = None, ttl: int = 60) -> pd.DataFrame:
    return _conn().query(sql, params=params or {}, ttl=ttl)


def engine():
    return _conn().engine


def execute(sql: str, params: dict | None = None) -> None:
    with _conn().session as s:
        s.execute(text(sql), params or {})
        s.commit()


def execute_many(sql: str, param_list: list[dict]) -> None:
    with _conn().session as s:
        for p in param_list:
            s.execute(text(sql), p)
        s.commit()


def write(sql: str, params: dict | None = None) -> int:
    with _conn().session as s:
        r = s.execute(text(sql), params or {})
        s.commit()
        return r.rowcount


def transaction(steps: list[tuple[str, dict]]) -> list[int]:
    out: list[int] = []
    with _conn().session as s:
        for sql, p in steps:
            out.append(s.execute(text(sql), p or {}).rowcount)
        s.commit()
    return out


def get_settings() -> dict:
    if schema_now() == FIRST:
        return login.get_settings()
    df = query("SELECT key, value FROM project_settings", ttl=0)
    return dict(zip(df["key"], df["value"]))


def set_settings(values: dict) -> None:
    if schema_now() == FIRST:
        return login.set_settings(values)
    with _conn().session as s:               # table and its RLS come with the project
        _put_settings(s, values)
        s.commit()


def _put_settings(s, values: dict) -> None:
    for k, v in values.items():
        s.execute(text("""INSERT INTO project_settings (key, value) VALUES (:k, :v)
                          ON CONFLICT (key) DO UPDATE
                            SET value = EXCLUDED.value, updated_at = now()"""),
                  {"k": k, "v": None if v is None else str(v)})


# ------------------------------------------------- list of projects, access
_REGISTRY_DDL = (
    """CREATE TABLE IF NOT EXISTS public.app_projects (
         schema_name text primary key,
         name        text not null,
         active      boolean not null default true,
         created_by  text,
         created_at  timestamptz not null default now())""",
    "ALTER TABLE public.app_projects ENABLE ROW LEVEL SECURITY",
    """CREATE TABLE IF NOT EXISTS public.app_project_access (
         username    text not null,
         schema_name text not null,
         primary key (username, schema_name))""",
    "ALTER TABLE public.app_project_access ENABLE ROW LEVEL SECURITY",
)


def _first_name(s) -> str:
    """The name the first project already goes by, from Shop fab plan."""
    try:
        v = s.execute(text("SELECT value FROM public.project_settings "
                           "WHERE key = 'fab_projects'")).scalar()
        return next(p["name"] for p in json.loads(v or "[]")
                    if p.get("source") == "tracking" and p.get("name"))
    except Exception:
        s.rollback()
        return "Project 1"


@st.cache_resource
def ensure_registry(base: str) -> bool:
    """Once per database: the two tables above, with the project already in the app
    on the list and everybody who can sign in today allowed into it. Raises if it
    can't, so a failure isn't cached - and nobody is let in on a guess."""
    there = text("SELECT to_regclass('public.app_projects') IS NOT NULL "
                 "AND to_regclass('public.app_project_access') IS NOT NULL")
    with login._conn_for(base).session as s:
        if s.execute(there).scalar():
            return True
        name = _first_name(s)
        s.execute(text("SELECT pg_advisory_xact_lock(756002)"))
        if not s.execute(there).scalar():
            for stmt in _REGISTRY_DDL:
                s.execute(text(stmt))
            s.execute(text("INSERT INTO public.app_projects (schema_name, name) "
                           "VALUES ('public', :n)"), {"n": name})
            s.execute(text("INSERT INTO public.app_project_access (username, schema_name) "
                           "SELECT username, 'public' FROM public.user_credentials "
                           "WHERE permission <> 'all'"))
        s.commit()
    return True


def all_projects(base: str | None = None, hidden: bool = False) -> pd.DataFrame:
    """schema_name, name, active, created_at - oldest first."""
    base = base or login._conn_name()
    ensure_registry(base)
    df = login._conn_for(base).query(
        "SELECT schema_name, name, active, created_at FROM public.app_projects "
        "ORDER BY created_at, schema_name", ttl=30)
    return df if hidden else df[df["active"]].reset_index(drop=True)


def access() -> dict[str, set[str]]:
    """{username: schemas}. An admin ('all') opens every project and has no rows."""
    ensure_registry(login._conn_name())
    out: dict[str, set[str]] = {}
    df = login.query("SELECT username, schema_name FROM public.app_project_access", ttl=30)
    for u, sc in zip(df["username"], df["schema_name"]):
        out.setdefault(u, set()).add(sc)
    return out


def mine(username: str, permission: str) -> dict[str, str]:
    """{schema: project name} this user may open, oldest project first."""
    df = all_projects()
    if permission != "all":
        df = df[df["schema_name"].isin(access().get(username, set()))]
    return dict(zip(df["schema_name"], df["name"]))


def set_access(username: str, schemas: list[str]) -> None:
    """Replace which of the listed (not hidden) projects this user may open."""
    shown = list(all_projects()["schema_name"])
    login.transaction(
        [("DELETE FROM public.app_project_access "
          "WHERE username = :u AND schema_name = ANY(:s)", {"u": username, "s": shown})]
        + [("INSERT INTO public.app_project_access (username, schema_name) VALUES (:u, :s)",
            {"u": username, "s": s}) for s in schemas if s in shown])


def drop_access(username: str) -> None:
    login.execute("DELETE FROM public.app_project_access WHERE username = :u", {"u": username})


def save(schema: str, name: str, active: bool) -> None:
    login.execute("UPDATE public.app_projects SET name = :n, active = :a WHERE schema_name = :s",
                  {"n": name, "a": active or schema == FIRST, "s": schema})


def create(name: str, start: str, target: str, users: list[str], by: str) -> str:
    """New empty project, all or nothing. Returns its schema. Tables are copied
    from the first project's - columns, checks, indexes, id numbering of their own -
    but none of its rows."""
    base = login._conn_name()
    ensure_registry(base)
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "project"
    schema = PREFIX + slug
    with login._conn_for(base).session as s:
        s.execute(text("SELECT pg_advisory_xact_lock(756003)"))
        n = 1
        while s.execute(text("SELECT to_regnamespace(:s) IS NOT NULL"), {"s": schema}).scalar():
            n += 1
            schema = f"{PREFIX}{slug}_{n}"
        if not _SCHEMA_RE.match(schema):
            raise ValueError("not a project schema")
        q = f'"{schema}"'
        s.execute(text(f"CREATE SCHEMA {q}"))
        s.execute(text("SET LOCAL search_path TO public"))     # names below print unqualified
        # one the app has not needed yet (say no drawing was ever uploaded) is made by
        # the app in the new project the first time it's needed, as in any other
        tables = [t for t in TABLES if s.execute(
            text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{t}"}).scalar()]
        for t in tables:
            s.execute(text(f"CREATE TABLE {q}.{t} (LIKE public.{t} INCLUDING ALL "
                           "EXCLUDING INDEXES)"))
            s.execute(text(f"ALTER TABLE {q}.{t} ENABLE ROW LEVEL SECURITY"))
        # keys and indexes under their own names: the app looks some up by name,
        # and LIKE would have made up new ones
        for t in tables:
            for name_, def_ in s.execute(text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE "
                    "conrelid = to_regclass(:t) AND contype IN ('p','u','f') "
                    "ORDER BY contype <> 'p'"), {"t": f"public.{t}"}).all():
                s.execute(text(f'ALTER TABLE {q}.{t} ADD CONSTRAINT "{name_}" '
                               + def_.replace("REFERENCES ", f"REFERENCES {q}.")))
            for (def_,) in s.execute(text(
                    "SELECT pg_get_indexdef(indexrelid) FROM pg_index i WHERE indrelid = "
                    "to_regclass(:t) AND NOT EXISTS (SELECT 1 FROM pg_constraint c "
                    "WHERE c.conindid = i.indexrelid)"), {"t": f"public.{t}"}).all():
                s.execute(text(def_.replace(" ON public.", f" ON {q}.", 1).replace(":", "\\:")))
        if s.execute(text("SELECT to_regprocedure('public.set_updated_at()') IS NOT NULL")).scalar():
            for t in ("spools", "inventory"):
                s.execute(text(f"CREATE TRIGGER trg_{t}_updated_at BEFORE UPDATE ON {q}.{t} "
                               "FOR EACH ROW EXECUTE FUNCTION public.set_updated_at()"))
        keep = {k: v for k, v in login.get_settings().items() if k in _COPY_SETTINGS and v}
        s.execute(text(f'SET LOCAL search_path TO {q}'))
        _put_settings(s, {**keep, "plan_start": start, "target_date": target,
                          "scope": "all",
                          "fab_projects": json.dumps(
                              [{"id": "p1", "name": name, "source": "tracking",
                                "show": True, "client": False}], separators=(",", ":"))})
        s.execute(text("INSERT INTO public.app_projects (schema_name, name, created_by) "
                       "VALUES (:s, :n, :b)"), {"s": schema, "n": name, "b": by})
        for u in users:
            s.execute(text("INSERT INTO public.app_project_access (username, schema_name) "
                           "VALUES (:u, :s)"), {"u": u, "s": schema})
        s.commit()
    return schema


def find_label(code: str, schemas: list[str]) -> str | None:
    """Which of these projects a scanned spool label belongs to."""
    for sc in schemas:
        if not conn_for(login._conn_name(), sc).query(
                "SELECT 1 FROM spools WHERE qr_id = :c LIMIT 1", params={"c": code}, ttl=0).empty:
            return sc
    return None
