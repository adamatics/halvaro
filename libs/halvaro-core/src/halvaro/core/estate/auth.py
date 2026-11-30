"""Who is calling an app, verified (ADR 0027): the token the AdaLab middleware forwards, checked in the app container, and the identity, groups and token
exchanges that follow from it. Needs the extra `halvaro-core[auth]` (PyJWT with cryptography); importing `halvaro.core.estate` works without it.

    from halvaro.core.estate.auth import Verifier
    verifier = Verifier()                                   # the AdaLab realm; keys from its discovery document, cached
    me = verifier.identity(request.headers)                 # Identity, or AuthError (401) / AuthUnavailable (503)
    estate = AsyncEstateClient(me.delegate(), transport=...)   # delegated calls carry the verified token unchanged

The rules (ADR 0027, and the platform's documented behaviour):
- the token is `X-Forwarded-AdalabAccessToken`, else `Authorization: Bearer` (the programmatic path, which the middleware echoes in the same header anyway);
- verified: signed by a key of the realm's key set (RS256 or ES256 only, and the key's type must match the algorithm), issued by the realm, not expired (30 s
  leeway). The audience is never checked: the platform does not issue tokens for the app's client, so checking it would refuse every browser user;
- the identity comes from the verified claims only; an `X-Forwarded-User` that disagrees with the verified email is refused as forged (a request that did not
  pass the middleware, for example over the in-cluster route);
- fail closed: no token or a token that does not verify is AuthError (401); a key set that cannot be fetched is AuthUnavailable (503). Nothing falls back to
  trusting the headers;
- the token goes only to the issuer's own address (discovery, keys, userinfo, token exchange) or, through the estate client, to estate apps. It is never
  logged, never in an error text, never in a repr.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit

from .client import ForwardedToken, Transport, UrllibTransport
from .protocol import EstateError, Request, Response

DEFAULT_ISSUER = "https://adalab.adamatics.com/keycloak/auth/realms/adalab"
TOKEN_HEADER = "x-forwarded-adalabaccesstoken"
USER_HEADER = "x-forwarded-user"
ALGORITHMS = ("RS256", "ES256")
EXCHANGE_GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"
SHARED_CLIENTS = frozenset({"jupyterhub"})           # exchanging as these needs a secret shared across the platform: never done here (ADR 0027)


class AuthError(EstateError):
    """The caller is not signed in, or the sign-in does not verify (401). `code` says which: missing_token, invalid_token, token_expired, wrong_issuer,
    forged_header, exchange_refused."""

    def __init__(self, message: str, *, code: str = "invalid_token", status: int = 401, try_next: str | None = "Reload the page to sign in again."):
        super().__init__(message, status=status, code=code, try_next=try_next)


class AuthUnavailable(AuthError):
    """The sign-in cannot be checked right now: the realm's discovery document or key set did not answer (503). Never an excuse to skip the check."""

    def __init__(self, message: str):
        super().__init__(message, code="auth_unavailable", status=503, try_next="Try again in a minute; if it persists, the platform's sign-in service is down.")


@dataclass(frozen=True)
class Identity:
    """The caller, from the claims of a verified token. `token` is kept for delegated calls only: it is left out of repr and comparisons."""

    subject: str
    email: str | None
    name: str | None
    username: str | None
    client: str | None                    # azp: the client the token was issued to
    roles: tuple[str, ...]                # realm roles
    expires_at: int                       # exp, seconds since the epoch
    token: str = field(repr=False, compare=False)

    @property
    def display(self) -> str:
        """The name to show: the full name, else the user name, else the email, else the subject."""
        return self.name or self.username or self.email or self.subject

    def seconds_left(self, now: float | None = None) -> int:
        return max(0, int(self.expires_at - (time.time() if now is None else now)))

    def delegate(self) -> ForwardedToken:
        """The token provider for delegated calls (AsyncEstateClient, EstateClient): the verified token, unchanged."""
        return ForwardedToken(self.token)


def token_from(headers: Mapping[str, str]) -> str | None:
    """The caller's token: the forwarded header of the middleware, else a bearer of the Authorization header; None when there is neither."""
    lower = {str(k).lower(): str(v) for k, v in headers.items()}
    if (t := lower.get(TOKEN_HEADER, "").strip()):
        return t
    auth = lower.get("authorization", "")
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        return auth[7:].strip()
    return None


def _origin(url: str) -> tuple[str, str]:
    p = urlsplit(url)
    return p.scheme, p.netloc


def _key_matches_algorithm(key: object, alg: str) -> bool:
    """RS256 needs an RSA key and ES256 an elliptic curve key: a token whose header names the other kind is refused before the signature is checked."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    return isinstance(key, rsa.RSAPublicKey) if alg == "RS256" else isinstance(key, ec.EllipticCurvePublicKey)


def _https_get(url: str, timeout_s: float = 5.0) -> bytes:
    if not (url.startswith("https://") or url.startswith(("http://127.0.0.1", "http://localhost"))):
        raise AuthUnavailable("the sign-in service must be reached over https")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "halvaro-estate/1"})  # noqa: S310 (scheme checked above)
    with urllib.request.urlopen(req, timeout=timeout_s) as r:  # noqa: S310 (an https address of the issuer, checked by the caller)
        return bytes(r.read())


class Verifier:
    """Checks tokens of one issuer. `fetch(url) -> bytes` reads the discovery document and the key set (default: urllib over https, 5 s); keys are kept for
    `key_cache_s` seconds, and a token with an unknown key id makes one early refresh (at most once a minute: key rotation)."""

    def __init__(self, issuer: str = DEFAULT_ISSUER, *, jwks_url: str | None = None, leeway_s: int = 30, key_cache_s: float = 600.0,
                 fetch: Callable[[str], bytes] | None = None, clock: Callable[[], float] = time.time):
        if not issuer.startswith("https://") and not issuer.startswith(("http://127.0.0.1", "http://localhost")):
            raise AuthError("the issuer must be an https address", code="config")
        self.issuer, self.leeway_s, self.key_cache_s = issuer.rstrip("/"), leeway_s, key_cache_s
        self._jwks_url, self._fetch, self._clock = jwks_url, fetch or _https_get, clock
        self._discovery: dict[str, Any] | None = None
        self._keys: dict[str, Any] = {}
        self._keys_at = 0.0
        self._lock = threading.Lock()

    # ------------------------------------------------------------ discovery and keys
    def _get_json(self, url: str) -> Any:
        if _origin(url) != _origin(self.issuer):
            raise AuthUnavailable(f"the issuer named an address outside its own ({urlsplit(url).netloc}); refused")
        try:
            return json.loads(self._fetch(url))
        except (OSError, urllib.error.URLError, ValueError) as e:
            raise AuthUnavailable(f"the sign-in service did not answer ({type(e).__name__})") from None

    def discovery(self) -> dict[str, Any]:
        """The issuer's OpenID discovery document (cached for the life of the verifier)."""
        if self._discovery is None:
            doc = self._get_json(f"{self.issuer}/.well-known/openid-configuration")
            if not isinstance(doc, dict) or doc.get("issuer", "").rstrip("/") != self.issuer:
                raise AuthUnavailable("the discovery document names another issuer")
            self._discovery = doc
        return self._discovery

    def endpoint(self, name: str) -> str:
        """An endpoint of the discovery document (jwks_uri, userinfo_endpoint, token_endpoint), on the issuer's own address."""
        if name == "jwks_uri" and self._jwks_url:
            return self._jwks_url
        url = self.discovery().get(name)
        if not isinstance(url, str) or _origin(url) != _origin(self.issuer):
            raise AuthUnavailable(f"the issuer has no {name} on its own address")
        return url

    def _load_keys(self) -> None:
        from jwt import PyJWKSet
        doc = self._get_json(self.endpoint("jwks_uri"))
        try:
            keys = {k.key_id: k for k in PyJWKSet.from_dict(doc).keys if k.key_id and (k.public_key_use in (None, "sig"))}
        except Exception as e:                             # noqa: BLE001 (a key set that does not parse is an unavailable check)
            raise AuthUnavailable(f"the key set did not parse ({type(e).__name__})") from None
        self._keys, self._keys_at = keys, self._clock()

    def needs_fetch(self, kid: str | None) -> bool:
        """Whether checking a token with this key id would read the network first (the async methods then run it in a thread)."""
        now = self._clock()
        stale = not self._keys or now - self._keys_at > self.key_cache_s
        unknown = kid not in self._keys and now - self._keys_at > 60
        return stale or unknown

    def _key(self, kid: str | None) -> Any:
        with self._lock:
            if self.needs_fetch(kid):
                self._load_keys()
            k = self._keys.get(kid or "")
        if k is None:
            raise AuthError("the token was signed with a key the issuer does not list", code="invalid_token")
        return k.key

    # ------------------------------------------------------------ the check
    def verify(self, token: str) -> Identity:
        """The Identity of a valid token; AuthError (401) or AuthUnavailable (503) otherwise."""
        import jwt
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AuthError("the sign-in token is not a signed token") from None
        alg = header.get("alg")
        if alg not in ALGORITHMS:
            raise AuthError("the sign-in token is signed with an algorithm that is not accepted (RS256 and ES256 only)")
        key = self._key(header.get("kid"))
        if not _key_matches_algorithm(key, str(alg)):
            raise AuthError("the sign-in token's algorithm does not match its key")
        try:
            claims = jwt.decode(token, key, algorithms=[str(alg)], issuer=self.issuer, leeway=self.leeway_s,
                                options={"verify_aud": False, "require": ["exp", "iat", "iss", "sub"]})
        except jwt.ExpiredSignatureError:
            raise AuthError("the sign-in has expired", code="token_expired") from None
        except jwt.InvalidIssuerError:
            raise AuthError("the sign-in token was issued by another identity provider", code="wrong_issuer") from None
        except Exception:                                  # noqa: BLE001 (whatever a crafted token provokes is a refused call, never a crash)
            raise AuthError("the sign-in token could not be verified") from None
        realm = claims.get("realm_access")
        roles = realm.get("roles", []) if isinstance(realm, dict) else []
        return Identity(subject=str(claims["sub"]), email=_text(claims.get("email")), name=_text(claims.get("name")),
                        username=_text(claims.get("preferred_username")), client=_text(claims.get("azp")),
                        roles=tuple(r for r in roles if isinstance(r, str)), expires_at=int(claims["exp"]), token=token)

    def identity(self, headers: Mapping[str, str]) -> Identity:
        """The verified caller of a request: the token of the headers, checked, and the forwarded user compared with it."""
        token = token_from(headers)
        if not token:
            raise AuthError("this request carries no sign-in: open the app through AdaLab", code="missing_token")
        me = self.verify(token)
        forwarded = {str(k).lower(): str(v) for k, v in headers.items()}.get(USER_HEADER, "").strip()
        if forwarded and me.email and forwarded.lower() != me.email.lower():
            raise AuthError("the forwarded user does not match the sign-in token; the request is refused", code="forged_header", try_next=None)
        return me

    async def aidentity(self, headers: Mapping[str, str]) -> Identity:
        """identity(), for async apps: the network is read (in a worker thread) only when the keys must be fetched."""
        import jwt
        token = token_from(headers)
        kid = None
        if token:
            try:
                kid = jwt.get_unverified_header(token).get("kid")
            except jwt.PyJWTError:
                kid = None
        if token and self.needs_fetch(kid):
            return await asyncio.to_thread(self.identity, headers)
        return self.identity(headers)


def _text(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None


# ------------------------------------------------------------ userinfo and groups

def userinfo_request(verifier: Verifier, me: Identity) -> Request:
    return Request("GET", verifier.endpoint("userinfo_endpoint"), {"Authorization": f"Bearer {me.token}", "Accept": "application/json"})


def userinfo_result(resp: Response) -> dict[str, Any]:
    if resp.status in (401, 403):
        raise AuthError("the sign-in service refused the token for userinfo", code="token_expired")
    if resp.status != 200:
        raise AuthUnavailable(f"userinfo answered {resp.status}")
    try:
        doc = json.loads(resp.body)
    except ValueError:
        raise AuthUnavailable("userinfo answered something that is not JSON") from None
    return doc if isinstance(doc, dict) else {}


class Directory:
    """The caller's groups (Azure groups through Keycloak: the `groups` claim of the issuer's userinfo), cached per subject for at most the token's remaining
    lifetime and never longer than `cache_s`. Sync with `groups`, async with `agroups` (a transport per method, as the estate clients take)."""

    def __init__(self, verifier: Verifier, *, cache_s: float = 300.0, clock: Callable[[], float] = time.time):
        self.verifier, self.cache_s, self._clock = verifier, cache_s, clock
        self._cache: dict[str, tuple[float, tuple[str, ...]]] = {}

    def _hit(self, me: Identity) -> tuple[str, ...] | None:
        hit = self._cache.get(me.subject)
        return hit[1] if hit and self._clock() < hit[0] else None

    def _keep(self, me: Identity, info: dict[str, Any]) -> tuple[str, ...]:
        raw = info.get("groups") or []
        groups = tuple(sorted({g for g in raw if isinstance(g, str)})) if isinstance(raw, list) else ()
        self._cache[me.subject] = (self._clock() + min(self.cache_s, me.seconds_left(self._clock())), groups)
        return groups

    def groups(self, me: Identity, transport: Transport | None = None) -> tuple[str, ...]:
        if (hit := self._hit(me)) is not None:
            return hit
        resp = (transport or UrllibTransport()).send(userinfo_request(self.verifier, me), 10.0)
        return self._keep(me, userinfo_result(resp))

    async def agroups(self, me: Identity, transport: Any = None) -> tuple[str, ...]:
        if (hit := self._hit(me)) is not None:
            return hit
        req = userinfo_request(self.verifier, me)
        resp = await transport.send(req, 10.0) if transport is not None else await asyncio.to_thread(UrllibTransport().send, req, 10.0)
        return self._keep(me, userinfo_result(resp))


# ------------------------------------------------------------ token exchange (act as the user, never as the app)

def exchange_request(verifier: Verifier, me: Identity, audience: str, client_id: str, client_secret: str) -> Request:
    """The RFC 8693 token exchange of the caller's token for one valid at `audience`, authenticated as the app's own client (the platform injects
    _UA_CLIENT_ID and _UA_CLIENT_SECRET into the app; the app passes them, the library reads no credential)."""
    if not client_id or not client_secret:
        raise AuthError("a token exchange needs the app's own client id and secret", code="config", try_next=None)
    if client_id in SHARED_CLIENTS:
        raise AuthError(f"a token exchange as the shared client {client_id!r} is not done (ADR 0027): ask the platform to provision the exchange for this app",
                        code="exchange_refused", status=403, try_next=None)
    body = urlencode({"grant_type": EXCHANGE_GRANT, "client_id": client_id, "client_secret": client_secret, "subject_token": me.token,
                      "subject_token_type": ACCESS_TOKEN_TYPE, "requested_token_type": ACCESS_TOKEN_TYPE, "audience": audience}).encode()
    return Request("POST", verifier.endpoint("token_endpoint"), {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}, body)


def exchange_result(resp: Response, audience: str) -> str:
    """The exchanged access token, or an AuthError that names the audience. A refusal never falls back to the app's own credentials."""
    try:
        doc = json.loads(resp.body or b"{}")
    except ValueError:
        doc = {}
    if resp.status == 200 and isinstance(doc, dict) and isinstance(doc.get("access_token"), str):
        return str(doc["access_token"])
    desc = str(doc.get("error_description", "")) if isinstance(doc, dict) else ""
    if resp.status == 403 or "not allowed to exchange" in desc.lower():
        raise AuthError(f"the platform does not allow this app to exchange the user's token for {audience}", code="exchange_refused", status=403,
                        try_next="Ask a platform administrator to provision the token exchange for this app and audience.")
    raise AuthError(f"the token exchange for {audience} failed ({resp.status})", code="exchange_refused", status=resp.status if resp.status >= 400 else 502,
                    try_next=None)


def exchange(verifier: Verifier, me: Identity, audience: str, *, client_id: str, client_secret: str, transport: Transport | None = None) -> str:
    """The caller's token exchanged for `audience` (sync)."""
    return exchange_result((transport or UrllibTransport()).send(exchange_request(verifier, me, audience, client_id, client_secret), 10.0), audience)


async def aexchange(verifier: Verifier, me: Identity, audience: str, *, client_id: str, client_secret: str, transport: Any = None) -> str:
    """The caller's token exchanged for `audience` (async; `transport` an AsyncTransport, default the standard library in a thread)."""
    req = exchange_request(verifier, me, audience, client_id, client_secret)
    resp = await transport.send(req, 10.0) if transport is not None else await asyncio.to_thread(UrllibTransport().send, req, 10.0)
    return exchange_result(resp, audience)
