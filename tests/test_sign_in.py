import json
import re

import httpx
import pytest
from sesamcp.signin import LoginClient, LoginRejected

from tests import kit

WHO = LoginClient(client_id="c", client_name="Claude", redirect_uri="https://claude.ai/cb")
EMPTY = {"api_key": "", "email": "", "password": ""}
MINTED = {"result": {"data": {"json": {"id": "k7", "key": "ak2_minted"}}}}


def refusal(code, status):
    return httpx.Response(status, json={"error": {"json": {"message": "no", "data": {"code": code}}}})


async def login(answer, **form):
    seen = []

    def karakeep(request):
        seen.append(request)
        return answer
    return await kit.hooks(karakeep).check_login({**EMPTY, **form}, WHO), seen


async def test_a_pasted_key_is_checked_and_kept():
    grant, (request,) = await login(httpx.Response(200, json={}), api_key=" ak2_mine \n")
    assert grant == {"api_key": "ak2_mine"}
    assert request.url.path == "/api/v1/users/me" and request.headers["authorization"] == "Bearer ak2_mine"


async def test_email_and_password_become_a_key():
    grant, (request,) = await login(httpx.Response(200, json=MINTED), email=" a@b.c ", password=" p w ")
    assert grant == {"api_key": "ak2_minted", "key_id": "k7"}
    body = json.loads(request.content)["json"]
    assert request.url.path == "/api/trpc/apiKeys.exchange" and (body["email"], body["password"]) == ("a@b.c", " p w ")
    assert re.fullmatch(r"Claude, \d{4}-\d\d-\d\d \([0-9a-f]{4}\)", body["keyName"])


@pytest.mark.parametrize("answer,form,said", [
    (httpx.Response(403), {"api_key": "k"}, "User account: Read"), (httpx.Response(401), {"api_key": "k"}, "does not accept"),
    (httpx.Response(500), {"api_key": "k"}, "HTTP 500"),
    (refusal("UNAUTHORIZED", 401), {"email": "a", "password": "b"}, "Wrong email or password"),
    (refusal("TOO_MANY_REQUESTS", 429), {"email": "a", "password": "b"}, "10 in 15 minutes"),
    (httpx.Response(200, json=MINTED), {}, "API key"), (httpx.Response(200, json=MINTED), {"email": "a"}, "Password")])
async def test_a_refusal_is_explained(answer, form, said):
    with pytest.raises(LoginRejected, match=said):
        await login(answer, **form)


async def test_only_a_minted_key_is_revoked():
    seen = []
    hooks = kit.hooks(lambda r: (seen.append(r), httpx.Response(200, json={}))[1])
    await hooks.on_revoke({"api_key": "ak2_mine"})
    assert not seen
    await hooks.on_revoke({"api_key": "ak2_minted", "key_id": "k7"})
    assert seen[0].method == "POST" and seen[0].url.path == "/api/trpc/apiKeys.revoke"
    assert json.loads(seen[0].content) == {"json": {"id": "k7"}} and seen[0].headers["authorization"] == "Bearer ak2_minted"


def test_the_page_has_the_key_first_and_the_password_folded():
    fields = [f.to_login_field() for f in kit.service().fields]
    assert [bool(f.group) for f in fields] == [False, True, True]
    theme = kit.service().theme.page_theme
    assert theme.logo.startswith("data:image/svg+xml") and theme.light["accent"] == "#0f172a" and theme.dark["accent"] == "#3268f1"
