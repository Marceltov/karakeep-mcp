# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx2==2.16.2"]
# ///
"""Fill an empty dev Karakeep with sample data through its API.

Run by the `seed` service in docker-compose.yaml. It signs up the dev account
(the first account of an instance becomes its admin), mints an API key from its
password, and creates tags, text bookmarks, two lists and a highlight. An
instance where the account already exists is left alone, so the service is
safe to run on every `docker compose up`.
"""

import os
import sys

import httpx2

URL = os.environ.get("KARAKEEP_URL", "http://karakeep:3000").rstrip("/")
NAME, EMAIL, PASSWORD = "Dev", "dev@example.com", "karakeep-mcp"

# title -> (text, tags, favourited)
BOOKMARKS = {
    "Sourdough starter notes": (
        "Feed the starter twice a day with equal weights of flour and water. "
        "It is ready when it doubles within six hours.", ["recipes"], True),
    "Borrow checker, explained": (
        "A value has one owner. References borrow it: many shared ones or one "
        "mutable one, never both at once.", ["reading", "rust"], False),
    "Packing list for the coast": (
        "Rain jacket, wool socks, a headlamp and the tide table.", ["travel"], False),
}


def trpc(http: httpx2.Client, procedure: str, payload: dict):
    response = http.post(f"/api/trpc/{procedure}", json={"json": payload})
    data = response.json()
    if "error" in data:
        error = data["error"]["json"]
        raise RuntimeError(f"{procedure}: {(error.get('data') or {}).get('code')} {error.get('message')}")
    return data["result"]["data"]["json"]


def main() -> None:
    with httpx2.Client(base_url=URL, timeout=60) as http:
        # Karakeep signs people up through Better Auth (the web app's /signup form).
        response = http.post("/api/auth/sign-up/email", json={"name": NAME, "email": EMAIL, "password": PASSWORD},
                             headers={"Origin": URL})
        if response.status_code == 422 or "exist" in response.text.lower():
            print(f"{EMAIL} exists already: leaving the instance as it is.")
            return
        if response.is_error:
            sys.exit(f"sign-up of {EMAIL}: HTTP {response.status_code} {response.text}")
        key = trpc(http, "apiKeys.exchange", {"keyName": "seed", "email": EMAIL, "password": PASSWORD})["key"]
    api = httpx2.Client(base_url=f"{URL}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=60)

    def call(method: str, path: str, body: dict | None = None) -> dict:
        response = api.request(method, path, json=body)
        if response.is_error:
            sys.exit(f"{method} {path}: HTTP {response.status_code} {response.text}")
        return response.json() if response.content else {}

    ids = {}
    for title, (text, tags, favourite) in BOOKMARKS.items():
        bookmark = call("POST", "/bookmarks", {"type": "text", "title": title, "text": text,
                                               "favourited": favourite})
        ids[title] = bookmark["id"]
        call("POST", f"/bookmarks/{bookmark['id']}/tags", {"tags": [{"tagName": t} for t in tags]})
    reading = call("POST", "/lists", {"name": "Read later", "icon": "📚"})
    call("PUT", f"/lists/{reading['id']}/bookmarks/{ids['Borrow checker, explained']}")
    call("POST", "/lists", {"name": "Recipes", "icon": "🍞", "type": "smart", "query": "#recipes"})
    text = BOOKMARKS["Borrow checker, explained"][0]
    start = text.index("A value has one owner.")
    call("POST", "/highlights", {"bookmarkId": ids["Borrow checker, explained"], "startOffset": start,
                                 "endOffset": start + len("A value has one owner."),
                                 "text": "A value has one owner.", "color": "yellow", "note": ""})
    print(f"Seeded {len(BOOKMARKS)} bookmarks, 2 lists and a highlight for {EMAIL}.")


if __name__ == "__main__":
    main()
