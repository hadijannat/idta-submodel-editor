# SPDX-License-Identifier: MPL-2.0
"""Supplier Studio with an exchange, on this computer only.

Serves the built Studio, the real application, and a sign-in service with three made-up
people. Without `--worker lab` a simulated worker reports every step as done: that
shows the screens and proves nothing about connectors. It needs a new folder, since it
would retire the connectors of a real one and record steps that never happened.
"""

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
import jwt  # noqa: E402
from jwt.algorithms import RSAAlgorithm  # noqa: E402

HOST, CLIENT, AUDIENCE = "127.0.0.1", "studio", "exchange"
READ, PROPOSE, APPROVE = "exchange:read", "exchange:propose", "exchange:approve"
REMOTE = {"negotiate": "buyerNegotiationId", "transfer": "transferId"}
PEOPLE = {
    "ann.author": [READ, PROPOSE],
    "ben.approver": [READ, APPROVE],
    "eve.outsider": [],
}


def sign_in_service(issuer, studio, org, people=PEOPLE):
    """Authorization code with PKCE. A person is chosen instead of a password."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = {**RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "k1"}
    back, codes = studio + "/studio-assets/signed-in.html", {}

    def discovery(_):
        return JSONResponse(
            {
                "issuer": issuer,
                "authorization_endpoint": issuer + "/authorize",
                "token_endpoint": issuer + "/token",
                "jwks_uri": issuer + "/keys",
            }
        )

    def authorize(request):
        q = request.query_params
        right = (
            q.get("response_type") == "code"
            and q.get("client_id") == CLIENT
            and q.get("redirect_uri") == back
            and q.get("code_challenge_method") == "S256"
        )
        if not right:
            return JSONResponse({"error": "invalid_request"}, 400)
        who = q.get("person")
        if who is None:
            links = "".join(
                f'<p><a href="?{urlencode({**q, "person": p})}">{p}</a></p>'.replace(
                    "&", "&amp;"
                )
                for p in people
            )
            return HTMLResponse(
                f"<title>Test sign-in</title><h1>Sign in as</h1>{links}"
            )
        if who not in people:
            return JSONResponse({"error": "access_denied"}, 403)
        code = secrets.token_urlsafe()
        codes[code] = who, q.get("code_challenge")
        answer = {"code": code, "state": q.get("state", ""), "iss": issuer}
        return RedirectResponse(back + "?" + urlencode(answer))

    async def token(request):
        form = await request.form()
        who, challenge = codes.pop(form.get("code"), (None, None))
        digest = hashlib.sha256(str(form.get("code_verifier")).encode()).digest()
        proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if who is None or proof != challenge or form.get("redirect_uri") != back:
            return JSONResponse({"error": "invalid_grant"}, 400)
        claims = {
            "iss": issuer,
            "aud": AUDIENCE,
            "sub": who,
            "org": org,
            "exp": int(time.time()) + 3600,
            "permissions": people[who],
        }
        made = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})
        return JSONResponse({"access_token": made, "expires_in": 3600})

    return Starlette(
        routes=[
            Route("/.well-known/openid-configuration", discovery),
            Route("/keys", lambda _: JSONResponse({"keys": [jwk]})),
            Route("/authorize", authorize),
            Route("/token", token, methods=["POST"]),
        ],
        middleware=[Middleware(CORSMiddleware, allow_origins=[studio])],
    )


def studio_app(application, dist, restart):
    """The built Studio in front of the application, as nginx serves it."""
    dist = dist.resolve()

    def page(request):
        found = (dist / request.path_params["path"]).resolve()
        inside = found.is_relative_to(dist) and found.is_file()
        return FileResponse(found if inside else dist / "index.html")

    def lose(_):
        restart.touch()
        return JSONResponse({"restarting": True})

    pages = Starlette(
        routes=[
            Route("/stand/restart-connectors", lose, methods=["POST"]),
            Route("/{path:path}", page),
        ]
    )

    async def app(scope, receive, send):
        api = scope["type"] == "lifespan" or scope["path"].startswith(
            ("/api", "/health")
        )
        await (application if api else pages)(scope, receive, send)

    return app


def simulated(root, org, restart):
    """Report each due step as done, one a second."""
    from app.services.exchange import claims, operations
    from app.services.exchange.store import Conflict, Store, sha

    store, life = Store(root), sha(secrets.token_bytes())
    operations.open_epoch(store, org, life, {"observed": "stand"}, int(time.time()))
    while True:
        time.sleep(1)
        now = int(time.time())
        if restart.exists():
            restart.unlink()
            life = sha(secrets.token_bytes())
            operations.open_epoch(store, org, life, {"observed": "stand"}, now)
        for item in operations.due(store, org, life, now)[:1]:
            try:
                held = claims.claim(
                    store, org, item["id"], "stand", item["epoch"], now, 180
                )
                done = {"simulated": True}
                if item["kind"] in REMOTE:
                    done[REMOTE[item["kind"]]] = remote = str(uuid.uuid4())
                    held.prepare(held.read(now)["intent"], now)
                    held.bind(remote, now)
                held.finish(done, now)
            except Conflict as exc:
                print("stand:", exc, file=sys.stderr)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True, help="private exchange folder")
    p.add_argument("--dist", type=Path, default=ROOT / "frontend/dist")
    p.add_argument("--port", type=int, default=18080)
    p.add_argument("--org", default="supplier")
    p.add_argument("--worker", choices=("simulated", "lab"), default="simulated")
    a = p.parse_args()
    a.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if a.worker == "simulated" and any(a.root.iterdir()):
        p.error("the simulated worker needs an empty folder")
    root, restart = a.root.resolve(), a.root.resolve().parent / "restart-connectors"
    studio, issuer = f"http://{HOST}:{a.port}", f"http://{HOST}:{a.port + 1}"
    # Every screen names the parties, so it also says what kind of stand this is.
    label = " (simulated)" if a.worker == "simulated" else ""
    os.environ.update(
        EXCHANGE_ENABLED="true",
        EXCHANGE_ROOT=str(root),
        EXCHANGE_PROVIDER="supplier" + label,
        EXCHANGE_RECIPIENT="buyer" + label,
        OIDC_ENABLED="true",
        OIDC_ISSUER_URL=issuer,
        OIDC_CLIENT_ID=CLIENT,
        OIDC_AUDIENCE=AUDIENCE,
    )
    from app.main import app as application

    people = uvicorn.Config(
        sign_in_service(issuer, studio, a.org), HOST, a.port + 1, log_level="warning"
    )
    threading.Thread(target=uvicorn.Server(people).run, daemon=True).start()
    if a.worker == "simulated":
        args = root, a.org, restart
        threading.Thread(target=simulated, args=args, daemon=True).start()
    print(json.dumps({"studio": studio, "worker": a.worker}), flush=True)
    uvicorn.run(
        studio_app(application, a.dist, restart),
        host=HOST,
        port=a.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
