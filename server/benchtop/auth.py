"""Authentication, accounts and per-user state (progress, drafts, paths, run history).

Modes (``BENCHTOP_AUTH``):

* ``auto`` (default): ``ldap`` when ``BENCHTOP_LDAP_URL`` is set, otherwise ``accounts``.
* ``accounts``: username/password accounts stored by Benchtop, with session
  cookies. The first account (or ``BENCHTOP_ADMIN_USERNAME``) becomes an admin.
* ``ldap``: people sign in with their directory account (LDAP or Active
  Directory). Benchtop keeps a profile for their progress; the directory keeps
  the password. Local accounts, such as the bootstrap admin, still work unless
  ``BENCHTOP_LDAP_ALLOW_LOCAL=false``.
* ``open``: no sign-in. Everyone is the built-in ``local`` user (your own machine).
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import db as dbmod
from .config import Settings
from .db import BaseDB, User, verify_password
from .ldap_auth import LdapAuthenticator, LdapError

log = logging.getLogger("benchtop.auth")

COOKIE = "bt_session"
current_user: contextvars.ContextVar[User | None] = contextvars.ContextVar("current_user", default=None)

# Reachable without a session.
PUBLIC_PREFIXES = ("/api/meta", "/api/me", "/api/auth/", "/api/health", "/healthz")
ADMIN_PREFIXES = ("/api/admin/",)
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
DIRECTORY_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._@\\-]{0,127}$")


class Credentials(BaseModel):
    username: str
    password: str
    display_name: str | None = None


class NewUser(Credentials):
    role: str = "learner"


class UserPatch(BaseModel):
    role: str | None = None
    password: str | None = None


class ProgressUpdate(BaseModel):
    lessons: list[str]
    state: str | None  # "done" | "known" | None (clear)


class LastLesson(BaseModel):
    lesson: str


class PathChoice(BaseModel):
    course: str
    path: str | None  # None: stop following a path


class Draft(BaseModel):
    code: str


def _validate(username: str, password: str) -> str:
    username = username.strip().lower()
    if not USERNAME.match(username):
        raise HTTPException(400, "Usernames are 2-32 characters: lowercase letters, digits, dots, dashes and underscores.")
    if len(password) < 8:
        raise HTTPException(400, "Passwords need at least 8 characters.")
    return username


def is_scenario_write(request: Request) -> bool:
    """A change to a course's shared scenario: faults, traffic, resets."""
    p = request.url.path
    return request.method != "GET" and p.startswith("/api/courses/") and "/scenario" in p


def install(app: FastAPI, settings: Settings, db: BaseDB, path_exists=lambda course, path: True) -> None:
    mode = settings.auth_mode
    seen: dict[str, float] = {}
    local: dict[str, User | None] = {"user": None}
    directory = LdapAuthenticator(settings.ldap) if mode == "ldap" else None
    dbmod.SESSION_TTL_S = settings.session_days * 24 * 3600
    app.state.auth_mode = mode
    app.state.ldap = directory

    async def bootstrap() -> None:
        await db.start()
        if mode == "open":
            user = await db.get_user_by_username("local")
            local["user"] = user or await db.create_user("local", "You", "", "admin")
        if settings.admin_username and settings.admin_password:
            existing = await db.get_user_by_username(settings.admin_username)
            if not existing:
                await db.create_user(settings.admin_username, settings.admin_username, settings.admin_password, "admin")
                log.info("created admin account %s", settings.admin_username)
            elif existing.role != "admin":
                await db.set_role(existing.id, "admin")
        log.info("auth mode %s, %s storage", mode, db.kind)

    app.router.on_startup.append(bootstrap)
    app.router.on_shutdown.append(db.close)

    async def resolve(request: Request) -> User | None:
        if mode == "open":
            return local["user"]
        token = request.cookies.get(COOKIE)
        return await db.session_user(token) if token else None

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        user = await resolve(request)
        if user is None and not path.startswith(PUBLIC_PREFIXES):
            return JSONResponse({"detail": "Sign in to continue."}, status_code=401)
        if path.startswith(ADMIN_PREFIXES) and (user is None or user.role != "admin"):
            return JSONResponse({"detail": "Admins only."}, status_code=403)
        if is_scenario_write(request) and settings.scenario_control == "admins" and (user is None or user.role != "admin"):
            return JSONResponse({"detail": "Only admins can change the shared scenario on this deployment."}, status_code=403)
        request.state.user = user
        token = current_user.set(user)
        try:
            if user and time.time() - seen.get(user.id, 0) > 60:
                seen[user.id] = time.time()
                await db.touch(user.id)
            return await call_next(request)
        finally:
            current_user.reset(token)

    def set_cookie(response: Response, token: str) -> None:
        response.set_cookie(COOKIE, token, max_age=settings.session_days * 24 * 3600, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/")

    async def signup_open() -> bool:
        return mode == "accounts" and (settings.signup == "open" or await db.count_users() == 0)

    # ------------------------------------------------------------ session
    @app.get("/api/me")
    async def me(request: Request) -> dict:
        user = await resolve(request)
        return {
            "auth": mode,
            "user": user.public() if user else None,
            "signup": await signup_open(),
            "storage": db.kind,
            "scenario_control": settings.scenario_control,
            "ldap": {"label": settings.ldap.label, "allow_local": settings.ldap.allow_local} if mode == "ldap" else None,
        }

    @app.post("/api/auth/signup")
    async def signup(body: Credentials, response: Response) -> dict:
        if mode != "accounts":
            raise HTTPException(400, "Accounts come from the directory here: sign in with your directory account." if mode == "ldap" else "This lab doesn't use accounts.")
        first = await db.count_users() == 0
        if settings.signup != "open" and not first:
            raise HTTPException(403, "Sign-up is closed. Ask an admin for an account.")
        username = _validate(body.username, body.password)
        try:
            user = await db.create_user(username, (body.display_name or username).strip()[:64], body.password, "admin" if first else "learner")
        except ValueError:
            raise HTTPException(409, "That username is taken.")
        set_cookie(response, await db.create_session(user.id))
        return {"user": user.public()}

    async def local_login(username: str, password: str) -> User | None:
        user = await db.get_user_by_username(username)
        if user and user.source == "local" and user.password_hash and verify_password(password, user.password_hash):
            return user
        return None

    async def directory_login(username: str, password: str) -> User | None:
        directory = app.state.ldap  # read per call, so tests can swap in a mock directory
        assert directory is not None
        try:
            ident = await asyncio.to_thread(directory.authenticate, username, password)
        except LdapError as e:
            log.error("ldap sign-in for %s failed: %s", username, e)
            # Let the bootstrap admin in while the directory is down.
            if settings.ldap.allow_local and (user := await local_login(username.strip().lower(), password)):
                return user
            raise HTTPException(503, "The directory is unreachable right now. Try again in a minute.")
        if ident is None:
            return None
        if not DIRECTORY_USERNAME.match(ident.username):
            raise HTTPException(400, "Your directory username has characters Benchtop can't use. Ask an admin.")
        existing = await db.get_user_by_username(ident.username)
        if existing and existing.source != "ldap":
            if not settings.ldap.link_local:
                raise HTTPException(409, f"A local Benchtop account already uses the name {ident.username!r}. Ask an admin to remove it, or enable BENCHTOP_LDAP_LINK_LOCAL.")
            await db.set_source(existing.id, "ldap")
        role = None
        if ident.is_admin is not None:
            role = "admin" if ident.is_admin else "learner"
        if settings.admin_username and ident.username == settings.admin_username.lower():
            role = "admin"
        if existing is None and role is None and await db.count_users() == 0:
            role = "admin"  # the very first person in becomes an admin, as with accounts
        return await db.upsert_external_user(ident.username, ident.display_name[:64], ident.email[:254], role, "ldap")

    @app.post("/api/auth/login")
    async def login(body: Credentials, response: Response) -> dict:
        if mode == "open":
            raise HTTPException(400, "This lab doesn't use accounts.")
        username = body.username.strip()
        user: User | None = None
        if mode == "ldap":
            user = await directory_login(username, body.password)
            if user is None and settings.ldap.allow_local:
                user = await local_login(username.lower(), body.password)
        else:
            user = await local_login(username.lower(), body.password)
        if user is None:
            raise HTTPException(401, "Wrong username or password.")
        set_cookie(response, await db.create_session(user.id))
        return {"user": user.public()}

    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response) -> dict:
        token = request.cookies.get(COOKIE)
        if token:
            await db.delete_session(token)
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # ------------------------------------------------------------ progress, paths & drafts
    @app.get("/api/progress")
    async def get_progress(request: Request) -> dict:
        return await db.progress(request.state.user.id)

    @app.put("/api/progress")
    async def put_progress(body: ProgressUpdate, request: Request) -> dict:
        if body.state not in ("done", "known", None):
            raise HTTPException(400, "state must be done, known or null")
        await db.set_progress(request.state.user.id, body.lessons[:500], body.state)
        return await db.progress(request.state.user.id)

    @app.put("/api/progress/last")
    async def put_last(body: LastLesson, request: Request) -> dict:
        await db.set_last(request.state.user.id, body.lesson)
        return {"ok": True}

    @app.put("/api/progress/path")
    async def put_path(body: PathChoice, request: Request) -> dict:
        if body.path is not None and not path_exists(body.course, body.path):
            raise HTTPException(404, f"Course {body.course} has no path {body.path!r}.")
        await db.set_path(request.state.user.id, body.course, body.path)
        return await db.progress(request.state.user.id)

    @app.get("/api/drafts/{pack}/{slug}")
    async def get_draft(pack: str, slug: str, request: Request) -> dict:
        return {"code": await db.get_draft(request.state.user.id, f"{pack}/{slug}")}

    @app.put("/api/drafts/{pack}/{slug}")
    async def put_draft(pack: str, slug: str, body: Draft, request: Request) -> dict:
        if len(body.code) > 100_000:
            raise HTTPException(413, "Draft too large")
        await db.put_draft(request.state.user.id, f"{pack}/{slug}", body.code)
        return {"ok": True}

    @app.delete("/api/drafts/{pack}/{slug}")
    async def delete_draft(pack: str, slug: str, request: Request) -> dict:
        await db.put_draft(request.state.user.id, f"{pack}/{slug}", None)
        return {"ok": True}

    @app.get("/api/history")
    async def history(request: Request, lesson: str | None = None) -> list[dict]:
        return await db.list_runs(request.state.user.id, lesson, 30)

    # ------------------------------------------------------------ admin
    @app.get("/api/admin/users")
    async def admin_users() -> list[dict]:
        return await db.list_users()

    @app.post("/api/admin/users")
    async def admin_create(body: NewUser) -> dict:
        if mode == "ldap" and not settings.ldap.allow_local:
            raise HTTPException(400, "Accounts come from the directory; local accounts are turned off.")
        username = _validate(body.username, body.password)
        if body.role not in ("admin", "learner"):
            raise HTTPException(400, "role must be admin or learner")
        try:
            user = await db.create_user(username, (body.display_name or username)[:64], body.password, body.role)
        except ValueError:
            raise HTTPException(409, "That username is taken.")
        return user.public()

    @app.patch("/api/admin/users/{user_id}")
    async def admin_patch(user_id: str, body: UserPatch, request: Request) -> dict:
        user = await db.get_user(user_id)
        if not user:
            raise HTTPException(404, "No such user")
        if body.role:
            if body.role not in ("admin", "learner"):
                raise HTTPException(400, "role must be admin or learner")
            if user.id == request.state.user.id and body.role != "admin":
                raise HTTPException(400, "You can't remove your own admin role.")
            await db.set_role(user_id, body.role)
        if body.password:
            if user.source != "local":
                raise HTTPException(400, "This person signs in with the directory; change the password there.")
            if len(body.password) < 8:
                raise HTTPException(400, "Passwords need at least 8 characters.")
            await db.set_password(user_id, body.password)
        return {"ok": True}

    @app.delete("/api/admin/users/{user_id}")
    async def admin_delete(user_id: str, request: Request) -> dict:
        if user_id == request.state.user.id:
            raise HTTPException(400, "You can't delete yourself.")
        await db.delete_user(user_id)
        return {"ok": True}
