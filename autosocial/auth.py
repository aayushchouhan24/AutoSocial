"""Panel login with Google. A person can use the panel only while their user record has hasAccess on
(toggle it on the Users page, or flip `hasAccess` on the `users` collection in MongoDB).
Emails in ADMIN_EMAILS always get access + admin rights."""
import asyncio
import html
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from . import db

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
ADMIN_EMAILS = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip()
ENABLED = bool(CLIENT_ID and CLIENT_SECRET)

OPEN_PATHS = ("/auth/", "/favicon")
MEDIA_DIRS = {"buffer", "clips", "director", "editor", "export", "music", "renders", "samples", "sfx"}
_cache: dict[str, tuple[float, dict | None]] = {}      # email -> (when, user): access changes apply within 5 s


def current_user(session) -> dict | None:
    email = session.get("email") if session is not None else None
    if not email:
        return None
    hit = _cache.get(email)
    if hit and time.time() - hit[0] < 5:
        return hit[1]
    u = db.user(email)
    _cache[email] = (time.time(), u)
    return u


def _page(title, body, status=200):
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AutoSocial · {html.escape(title)}</title>
<style>
:root{{--bg:#fafafa;--card:#fff;--fg:#0a0a0a;--muted:#737373;--border:#e5e5e5}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0a0a0a;--card:#171717;--fg:#fafafa;--muted:#a3a3a3;--border:#262626}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);
color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;padding:16px}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:32px;width:100%;max-width:380px;text-align:center}}
h1{{font-size:20px;margin:0 0 6px}}p{{color:var(--muted);margin:0 0 22px}}
a.btn{{display:inline-flex;gap:10px;align-items:center;justify-content:center;width:100%;padding:11px 16px;border-radius:9px;
border:1px solid var(--border);background:var(--fg);color:var(--bg);text-decoration:none;font-weight:600}}
a.link{{color:var(--muted);font-size:13px}}
</style></head><body><div class="card">{body}</div></body></html>""", status_code=status,
                        headers={"Cache-Control": "no-store"})


def _login_page(msg=""):
    note = f"<p style='color:#dc2626'>{html.escape(msg)}</p>" if msg else ""
    return _page("Sign in", f"""<h1>AutoSocial</h1><p>Sign in to open the panel.</p>{note}
<a class="btn" href="/auth/login"><svg width="18" height="18" viewBox="0 0 48 48"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z"/><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/></svg>Sign in with Google</a>""")


def _denied_page(u):
    return _page("Access denied", f"""<h1>Access denied</h1>
<p>{html.escape(u.get('email') or '')} is signed in but doesn't have access to this panel yet.
Ask the admin to turn on access for you.</p>
<a class="link" href="/auth/logout">Sign out / use another account</a>""", status=403)


def _redirect_uri(request: Request):
    base = PUBLIC_URL or str(request.base_url).rstrip("/")
    return base + "/auth/callback"


def install(app):
    if not ENABLED:
        print("WARNING: Google login is OFF (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set) - "
              "the panel is open to anyone who can reach it.", flush=True)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if not ENABLED or path.startswith(OPEN_PATHS):
            return await call_next(request)
        hit = _cache.get(request.session.get("email") or "")
        # a cache miss is a Mongo round trip: do it off the event loop so one slow lookup never stalls every request
        u = hit[1] if hit and time.time() - hit[0] < 5 else await asyncio.to_thread(current_user, request.session)
        if u and u.get("hasAccess"):
            request.state.user = u
            # data/ also holds Google cookies, OAuth secrets and tokens: only media folders are served
            if path.startswith("/media/") and path.split("/")[2] not in MEDIA_DIRS:
                return JSONResponse({"detail": "not found"}, status_code=404)
            if path.startswith("/media/") and os.getenv("MEDIA_ACCEL", "0") == "1":
                # signed in: let Nginx stream the file itself (fast, proper seeking for big videos)
                from urllib.parse import unquote
                rel = unquote(path[len("/media/"):])
                if ".." in rel.split("/") or rel.startswith("/"):
                    return JSONResponse({"detail": "bad path"}, status_code=400)
                from starlette.responses import Response
                return Response(headers={"X-Accel-Redirect": "/_media/" + path[len("/media/"):],
                                         "Cache-Control": "private, max-age=3600"})
            return await call_next(request)
        if path.startswith(("/api/", "/media/")):
            return JSONResponse({"detail": "access denied" if u else "sign in required"},
                                status_code=403 if u else 401)
        return _denied_page(u) if u else _login_page()

    # added after the guard so it runs first (sessions must be decoded before the guard reads them)
    app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or secrets.token_urlsafe(32),
                       session_cookie="autosocial_session", max_age=30 * 86400, same_site="lax",
                       https_only=PUBLIC_URL.startswith("https://"))

    @app.get("/auth/login")
    def login(request: Request):
        if not ENABLED:
            return RedirectResponse("/")
        state = secrets.token_urlsafe(24)
        request.session["oauth_state"] = state
        q = urlencode({"client_id": CLIENT_ID, "redirect_uri": _redirect_uri(request), "response_type": "code",
                       "scope": "openid email profile", "state": state, "prompt": "select_account"})
        return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + q)

    @app.get("/auth/callback")
    async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
        if error or not code:
            return _login_page("Sign-in was cancelled.")
        if not state or state != request.session.pop("oauth_state", None):
            return _login_page("Sign-in expired, please try again.")
        async with httpx.AsyncClient(timeout=20) as c:
            tok = await c.post("https://oauth2.googleapis.com/token", data={
                "code": code, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "redirect_uri": _redirect_uri(request), "grant_type": "authorization_code"})
            if tok.status_code != 200:
                return _login_page("Google sign-in failed, please try again.")
            info = await c.get("https://openidconnect.googleapis.com/v1/userinfo",
                               headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
        prof = info.json() if info.status_code == 200 else {}
        if not prof.get("email") or not prof.get("email_verified"):
            return _login_page("Your Google account has no verified email.")
        u = await asyncio.to_thread(db.login_user, prof["email"], prof.get("name"),
                                                   prof.get("picture"), ADMIN_EMAILS)
        _cache.pop(u["email"], None)
        request.session.clear()
        request.session["email"] = u["email"]
        return RedirectResponse("/")

    @app.get("/auth/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/")

    # ---- who am I + user management (admins only)
    def _admin(request: Request):
        u = getattr(request.state, "user", None)
        if ENABLED and not (u and u.get("isAdmin")):
            raise HTTPException(403, "admins only")
        return u

    @app.get("/api/me")
    def me(request: Request):
        u = getattr(request.state, "user", None) or {}
        return {"auth": ENABLED, "email": u.get("email"), "name": u.get("name"), "picture": u.get("picture"),
                "isAdmin": bool(u.get("isAdmin")) or not ENABLED}

    @app.get("/api/users")
    def users(request: Request):
        _admin(request)
        return db.find("users", sort=[("last_login", -1)])

    class UserPatch(BaseModel):
        hasAccess: bool | None = None
        isAdmin: bool | None = None

    @app.patch("/api/users/{uid}")
    def patch_user(uid: int, p: UserPatch, request: Request):
        me_ = _admin(request) or {}
        target = db.find_one("users", {"id": uid})
        if not target:
            raise HTTPException(404)
        if target["email"] == me_.get("email") and (p.hasAccess is False or p.isAdmin is False):
            raise HTTPException(400, "you can't remove your own access")
        vals = {k: v for k, v in p.model_dump().items() if v is not None}
        if vals.get("isAdmin"):
            vals["hasAccess"] = True
        db.update("users", {"id": uid}, vals)
        _cache.pop(target["email"], None)
        return {"ok": True}

    @app.delete("/api/users/{uid}")
    def delete_user(uid: int, request: Request):
        me_ = _admin(request) or {}
        target = db.find_one("users", {"id": uid})
        if target and target["email"] != me_.get("email"):
            db.delete("users", {"id": uid})
            _cache.pop(target["email"], None)
        return {"ok": True}


def ws_allowed(sock) -> bool:
    if not ENABLED:
        return True
    try:
        u = current_user(sock.session)
    except AssertionError:
        return False
    return bool(u and u.get("hasAccess"))
