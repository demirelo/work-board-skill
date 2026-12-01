"""Use T3 Code's local OAuth consent screen and public thread organization tool."""

import base64
import hashlib
import json
import secrets
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import t3


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, data=None, headers=None, form=False):
    headers = {**(headers or {})}
    body = None
    if data is not None:
        body = (urlencode(data) if form else json.dumps(data)).encode()
        headers["Content-Type"] = (
            "application/x-www-form-urlencoded" if form else "application/json"
        )
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            Request(url, data=body, headers=headers), timeout=6
        ) as response:
            limit = 200_000
            if response.headers.get_content_type() == "text/event-stream":
                seen = 0
                for line in response:
                    seen += len(line)
                    if seen > limit:
                        break
                    if line.startswith(b"data:"):
                        value = json.loads(line[5:])
                        if "id" in value:
                            return value, response.headers
                raise ValueError("T3 Code did not confirm the request.")
            raw = response.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("The T3 Code response exceeds the size limit.")
            return (json.loads(raw) if raw.strip() else {}), response.headers
    except HTTPError as e:
        if e.code in (401, 403):
            raise PermissionError("Connect T3 Code and allow thread changes.") from None
        raise ValueError(
            f"T3 Code returned HTTP {e.code}. Check the session before retrying."
        ) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError(
            "T3 Code did not confirm the request. Check the session before retrying."
        ) from None


class Access:
    def __init__(self, root=None):
        self.root = root or t3.base()
        self.lock = threading.Lock()
        self.pending = {}
        self.tokens = {}

    def identity(self):
        env = t3.environment(self.root)
        if not env:
            raise ValueError("Open this environment in T3 Code first.")
        return env, t3.local_origin(self.root)

    def connected(self, board):
        with self.lock:
            hit = self.tokens.get((str(board), t3.environment(self.root)))
        return bool(hit and hit[0] > time.time())

    def begin(self, board, local):
        env, origin = self.identity()
        callback = local + "/t3/callback"
        registered, _ = request(
            origin + "/oauth/mcp/register",
            {
                "client_name": "Work Board",
                "redirect_uris": [callback],
                "token_endpoint_auth_method": "none",
            },
        )
        client = registered.get("client_id")
        if not isinstance(client, str) or not client:
            raise ValueError("T3 Code could not register Work Board.")
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[0] > time.time()}
            if len(self.pending) >= 32:
                self.pending.pop(next(iter(self.pending)))
            self.pending[state] = (
                time.time() + 600,
                str(board),
                env,
                origin,
                callback,
                client,
                verifier,
            )
        return {
            "url": origin
            + "/oauth/mcp/authorize?"
            + urlencode(
                dict(
                    response_type="code",
                    client_id=client,
                    redirect_uri=callback,
                    resource=origin + "/mcp",
                    state=state,
                    code_challenge=challenge,
                    code_challenge_method="S256",
                )
            )
        }

    def finish(self, local, state, code):
        with self.lock:
            session = self.pending.pop(state, None)
        if (
            not session
            or session[0] < time.time()
            or session[4] != local + "/t3/callback"
            or not code
        ):
            raise ValueError("Connection cancelled or expired. Return to Work Board to try again.")
        _, board, env, origin, callback, client, verifier = session
        if (env, origin) != self.identity():
            raise ValueError("The T3 Code environment changed. Connect again.")
        result, _ = request(
            origin + "/oauth/mcp/token",
            dict(
                grant_type="authorization_code",
                code=code,
                client_id=client,
                redirect_uri=callback,
                code_verifier=verifier,
                resource=origin + "/mcp",
            ),
            form=True,
        )
        token = result.get("access_token")
        if not isinstance(token, str) or not token:
            raise ValueError("T3 Code did not issue access.")
        if "orchestration:operate" not in result.get("scope", "").split():
            raise ValueError(
                "T3 Code granted read access. Choose access for thread changes to archive from Work Board."
            )
        with self.lock:
            self.tokens[(board, env)] = (time.time() + int(result.get("expires_in", 3600)), token)

    def organize(self, board, owner, link, archive):
        env, origin = self.identity()
        if t3.link_environment(link or "", owner) != env:
            raise ValueError("This thread belongs to another T3 Code environment.")
        key = (str(board), env)
        with self.lock:
            hit = self.tokens.get(key)
        if not hit or hit[0] <= time.time():
            raise ValueError("Connect T3 Code before changing its archive.")
        headers = {
            "Authorization": "Bearer " + hit[1],
            "Accept": "application/json, text/event-stream",
        }

        def rpc(method, params, request_id=None):
            msg = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id is not None:
                msg["id"] = request_id
            reply, returned = request(origin + "/mcp", msg, headers)
            if request_id is not None and (
                reply.get("id") != request_id
                or "error" in reply
                or not isinstance(reply.get("result"), dict)
            ):
                raise ValueError(
                    "T3 Code did not confirm the request. Check the session before retrying."
                )
            return reply.get("result", {}), returned

        try:
            init, h = rpc(
                "initialize",
                dict(
                    protocolVersion="2025-11-25",
                    clientInfo={"name": "Work Board", "version": "1"},
                    capabilities={},
                ),
                1,
            )
            headers["MCP-Protocol-Version"] = init["protocolVersion"]
            if h.get("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = h["Mcp-Session-Id"]
            rpc("notifications/initialized", {})
            result, _ = rpc(
                "tools/call",
                {
                    "name": "t3_thread_organize",
                    "arguments": {
                        "threadId": owner,
                        "action": "archive" if archive else "unarchive",
                    },
                },
                2,
            )
        except PermissionError:
            with self.lock:
                self.tokens.pop(key, None)
            raise ValueError("Connect T3 Code again and allow thread changes.") from None
        if result.get("isError"):
            for item in result.get("content", []):
                try:
                    failure = json.loads(item["text"])
                except (KeyError, TypeError, ValueError):
                    continue
                if (
                    isinstance(failure, dict)
                    and failure.get("code") == "runtime_mode_escalation_denied"
                ):
                    raise ValueError(
                        "T3 Code requires a different permission level for this thread. Open it in T3 Code or choose the board archive."
                    )
        if result.get("isError") or not (result.get("content") or result.get("structuredContent")):
            raise ValueError(
                "T3 Code declined the change. Check its permissions and the session state."
            )
