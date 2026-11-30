"""The verified sign-in of apps (halvaro-generator#698, ADR 0027): tokens signed with real keys made in the test, the realm's discovery and key set served by a
fake fetch. What must hold: a good token gives the identity from its claims; the audience is never checked; an expired, foreign, unsigned, wrongly signed or
algorithm-confused token is refused; a forged X-Forwarded-User is refused; no token, no identity; an unreachable key set refuses (503), never lets through;
the token appears in no repr and no error; groups come from userinfo and are cached per user; a token exchange is act-as-user only. No network."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

jwt = pytest.importorskip("jwt")
pytest.importorskip("cryptography")

from cryptography.hazmat.primitives.asymmetric import ec, rsa  # noqa: E402
from halvaro.core.estate import Request, Response  # noqa: E402
from halvaro.core.estate.auth import AuthError, AuthUnavailable, Directory, Identity, Verifier, aexchange, exchange, token_from  # noqa: E402

ISSUER = "https://adalab.test/keycloak/auth/realms/adalab"
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def jwk(public_key, kid: str, alg: str) -> dict:
    algo = jwt.algorithms.RSAAlgorithm if alg == "RS256" else jwt.algorithms.ECAlgorithm
    d = json.loads(algo.to_jwk(public_key))
    return {**d, "kid": kid, "alg": alg, "use": "sig"}


KEYS = {"keys": [jwk(RSA_KEY.public_key(), "k1", "RS256"), jwk(EC_KEY.public_key(), "e1", "ES256")]}
DISCOVERY = {"issuer": ISSUER, "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs", "userinfo_endpoint": f"{ISSUER}/protocol/openid-connect/userinfo",
             "token_endpoint": f"{ISSUER}/protocol/openid-connect/token"}


class Fetch:
    def __init__(self, keys=KEYS, fail=False):
        self.keys, self.fail, self.urls = keys, fail, []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if self.fail:
            raise OSError("connection refused")
        return json.dumps(DISCOVERY if url.endswith("openid-configuration") else self.keys).encode()


def claims(**over) -> dict:
    now = int(time.time())
    base = {"iss": ISSUER, "sub": "u-123", "iat": now, "exp": now + 300, "aud": ["adaboard", "broker", "account"], "azp": "ua-app1",
            "email": "anna.berg@halvaro.example", "name": "Anna Berg", "preferred_username": "anna.berg", "realm_access": {"roles": ["offline_access", "member"]}}
    return {**base, **over}


def token(key=RSA_KEY, kid="k1", alg="RS256", **over) -> str:
    return jwt.encode(claims(**over), key, algorithm=alg, headers={"kid": kid})


def verifier(**kw) -> tuple[Verifier, Fetch]:
    f = kw.pop("fetch", None) or Fetch()
    return Verifier(ISSUER, fetch=f, **kw), f


def test_a_good_token_gives_the_identity_from_its_claims_and_the_audience_is_never_checked():
    v, f = verifier()
    me = v.verify(token(aud="some-other-client"))
    assert (me.subject, me.email, me.name, me.username, me.client) == ("u-123", "anna.berg@halvaro.example", "Anna Berg", "anna.berg", "ua-app1")
    assert me.roles == ("offline_access", "member") and me.display == "Anna Berg" and me.seconds_left() > 200
    assert f.urls == [f"{ISSUER}/.well-known/openid-configuration", f"{ISSUER}/protocol/openid-connect/certs"]
    v.verify(token())
    assert len(f.urls) == 2, "the keys are cached"


def test_an_es256_token_verifies_with_an_ec_key():
    v, _ = verifier()
    assert v.verify(token(key=EC_KEY, kid="e1", alg="ES256")).subject == "u-123"


@pytest.mark.parametrize("make,code", [
    (lambda: token(exp=int(time.time()) - 120), "token_expired"),
    (lambda: token(iss="https://evil.test/realms/x"), "wrong_issuer"),
    (lambda: token(key=OTHER_RSA), "invalid_token"),
    (lambda: token(kid="nope"), "invalid_token"),
    (lambda: jwt.encode(claims(), "shared-secret", algorithm="HS256", headers={"kid": "k1"}), "invalid_token"),
    (lambda: jwt.encode(claims(), None, algorithm="none"), "invalid_token"),
    (lambda: "not-a-token", "invalid_token"),
])
def test_a_bad_token_is_refused(make, code):
    v, _ = verifier()
    with pytest.raises(AuthError) as e:
        v.verify(make())
    assert e.value.code == code and e.value.status == 401


def test_a_token_whose_algorithm_does_not_match_its_key_is_refused():
    v, _ = verifier()
    with pytest.raises(AuthError, match="does not match its key"):
        v.verify(token(key=EC_KEY, kid="k1", alg="ES256"))         # an EC signature under the id of the RSA key


def test_an_unknown_key_id_refreshes_the_keys_once_for_rotation():
    rotated = {"keys": [jwk(OTHER_RSA.public_key(), "k2", "RS256")]}
    now = [1000.0]
    f = Fetch()
    v = Verifier(ISSUER, fetch=f, clock=lambda: now[0])
    v.verify(token())
    f.keys = rotated
    now[0] += 61
    assert v.verify(token(key=OTHER_RSA, kid="k2")).subject == "u-123"
    assert f.urls.count(f"{ISSUER}/protocol/openid-connect/certs") == 2


def test_an_unreachable_key_set_refuses_with_503_and_never_lets_through():
    v, _ = verifier(fetch=Fetch(fail=True))
    with pytest.raises(AuthUnavailable) as e:
        v.verify(token())
    assert e.value.status == 503 and e.value.code == "auth_unavailable"


def test_a_discovery_document_pointing_elsewhere_is_refused():
    class Evil(Fetch):
        def __call__(self, url):
            self.urls.append(url)
            return json.dumps({**DISCOVERY, "jwks_uri": "https://evil.test/certs"}).encode()

    v, _ = verifier(fetch=Evil())
    with pytest.raises(AuthUnavailable, match="own address"):
        v.verify(token())


def test_the_identity_of_a_request_and_a_forged_forwarded_user():
    v, _ = verifier()
    t = token()
    assert v.identity({"X-Forwarded-AdalabAccessToken": t, "X-Forwarded-User": "Anna.Berg@halvaro.example"}).email == "anna.berg@halvaro.example"
    assert v.identity({"Authorization": f"Bearer {t}"}).subject == "u-123"
    with pytest.raises(AuthError) as e:
        v.identity({"X-Forwarded-AdalabAccessToken": t, "X-Forwarded-User": "boss@halvaro.example"})
    assert e.value.code == "forged_header"
    with pytest.raises(AuthError) as e:
        v.identity({"X-Forwarded-User": "anna.berg@halvaro.example"})
    assert e.value.code == "missing_token"


def test_the_token_is_in_no_repr_and_no_error():
    v, _ = verifier()
    t = token()
    me = v.verify(t)
    assert t not in repr(me) and t not in str(me)
    for bad in (token(exp=int(time.time()) - 120), token(key=OTHER_RSA)):
        with pytest.raises(AuthError) as e:
            v.verify(bad)
        assert bad not in str(e.value) and bad not in repr(e.value)


def test_token_from_prefers_the_forwarded_header():
    assert token_from({"X-Forwarded-AdalabAccessToken": "a", "Authorization": "Bearer b"}) == "a"
    assert token_from({"authorization": "bearer b"}) == "b"
    assert token_from({"Authorization": "Basic x"}) is None


def test_the_async_identity_reads_the_keys_in_a_thread_then_from_the_cache():
    v, f = verifier()
    t = token()
    assert asyncio.run(v.aidentity({"X-Forwarded-AdalabAccessToken": t})).subject == "u-123"
    assert asyncio.run(v.aidentity({"X-Forwarded-AdalabAccessToken": t})).subject == "u-123"
    assert len(f.urls) == 2


class FakeTransport:
    def __init__(self, handler):
        self.handler, self.requests = handler, []

    def send(self, request: Request, timeout_s: float) -> Response:
        self.requests.append(request)
        return self.handler(request)


class FakeAsyncTransport(FakeTransport):
    async def send(self, request: Request, timeout_s: float) -> Response:  # type: ignore[override]
        self.requests.append(request)
        return self.handler(request)


def test_groups_come_from_userinfo_and_are_cached_per_user():
    v, _ = verifier()
    me = v.verify(token())
    t = FakeTransport(lambda r: Response(200, {"content-type": "application/json"}, json.dumps({"groups": ["Adamatics Aps", "Finance", 7]}).encode()))
    d = Directory(v)
    assert d.groups(me, t) == ("Adamatics Aps", "Finance") and d.groups(me, t) == ("Adamatics Aps", "Finance")
    assert len(t.requests) == 1 and t.requests[0].url == DISCOVERY["userinfo_endpoint"] and t.requests[0].headers["Authorization"] == f"Bearer {me.token}"
    other = v.verify(token(sub="u-999", email="carl@halvaro.example"))
    asyncio.run(d.agroups(other, FakeAsyncTransport(lambda r: Response(200, {}, b'{"groups": ["Grid"]}'))))
    assert d.groups(other, t) == ("Grid",)


def test_a_refused_userinfo_is_an_auth_error():
    v, _ = verifier()
    me = v.verify(token())
    with pytest.raises(AuthError):
        Directory(v).groups(me, FakeTransport(lambda r: Response(401)))


def test_a_token_exchange_acts_as_the_user_and_names_a_refusal():
    v, _ = verifier()
    me = v.verify(token())
    seen = []

    def handler(r: Request) -> Response:
        seen.append(dict(p.split("=", 1) for p in (r.body or b"").decode().split("&")))
        return Response(200, {"content-type": "application/json"}, b'{"access_token": "exchanged", "token_type": "Bearer"}')

    assert exchange(v, me, "jupyterhub", client_id="ua-app1", client_secret="s3", transport=FakeTransport(handler)) == "exchanged"
    form = seen[0]
    assert form["grant_type"].startswith("urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Atoken-exchange") and form["audience"] == "jupyterhub"
    assert form["client_id"] == "ua-app1" and form["subject_token"] == me.token
    refuse = FakeTransport(lambda r: Response(403, {}, b'{"error": "access_denied", "error_description": "Client not allowed to exchange"}'))
    with pytest.raises(AuthError) as e:
        asyncio.run(aexchange(v, me, "adaboard", client_id="ua-app1", client_secret="s3", transport=FakeAsyncTransport(refuse.handler)))
    assert e.value.code == "exchange_refused" and "adaboard" in str(e.value) and "s3" not in str(e.value)


def test_an_exchange_as_the_shared_client_is_never_done():
    v, _ = verifier()
    me = v.verify(token())
    t = FakeTransport(lambda r: Response(200, {}, b'{"access_token": "x"}'))
    with pytest.raises(AuthError, match="shared client"):
        exchange(v, me, "adaboard", client_id="jupyterhub", client_secret="x", transport=t)
    assert t.requests == []


def test_identity_keeps_the_token_out_of_comparisons():
    a = Identity("u", None, None, None, None, (), 1, token="t1")
    b = Identity("u", None, None, None, None, (), 1, token="t2")
    assert a == b and "t1" not in repr(a)
