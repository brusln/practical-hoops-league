"""Reads the team roles from the league Discord server and writes data.json
for the website. Runs on GitHub Actions every 10 minutes.

Needs one secret: DISCORD_TOKEN (the league bot's token).
The bot must be in the server and have the "Server Members Intent" turned on.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

API = "https://discord.com/api/v10"
TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
GUILD_NAME = os.environ.get("GUILD_NAME", "NBA (season 1)")
GUILD_ID = os.environ.get("GUILD_ID", "").strip()
OUT = os.path.join(os.path.dirname(__file__), "..", "data.json")

TEAMS = [
    "Denver Nuggets", "Memphis Grizzlies", "Sacramento Kings",
    "Oklahoma City Thunder", "Utah Jazz", "Los Angeles Lakers",
    "Boston Celtics", "Orlando Magic", "Indiana Pacers",
    "Brooklyn Nets", "Cleveland Cavaliers", "Atlanta Hawks",
]
# A member of a team who also has a role whose name contains one of these
# words is shown as that team's owner.
OWNER_WORDS = ["team owner", "franchise owner"]


def get(path):
    req = urllib.request.Request(API + path, headers={
        "Authorization": "Bot " + TOKEN,
        "User-Agent": "LeagueSiteBot (https://github.com, 1.0)",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def find_guild():
    if GUILD_ID:
        return GUILD_ID
    guilds = get("/users/@me/guilds")
    for g in guilds:
        if g["name"].strip().lower() == GUILD_NAME.lower():
            return g["id"]
    if len(guilds) == 1:
        return guilds[0]["id"]
    sys.exit("Could not find the server. Set GUILD_ID. Servers seen: "
             + ", ".join(g["name"] for g in guilds))


def all_members(gid):
    members, after = [], "0"
    while True:
        page = get(f"/guilds/{gid}/members?limit=1000&after={after}")
        members += page
        if len(page) < 1000:
            return members
        after = page[-1]["user"]["id"]


TAG = re.compile(r"^\s*[\(\[][^\)\]]*[\)\]]\s*")


def clean(name):
    """Drop tags like (OWNER) or [MOD] at the start and extra spaces."""
    name = name or ""
    while TAG.match(name):
        name = TAG.sub("", name, count=1)
    return " ".join(name.split())


def readable(name):
    return any(c.isalnum() for c in name)


def display_name(m):
    u = m["user"]
    for n in (m.get("nick"), u.get("global_name"), u["username"]):
        n = clean(n)
        if n and readable(n):
            return n
    return u["username"]


def main():
    if not TOKEN:
        sys.exit("DISCORD_TOKEN secret is missing.")
    gid = find_guild()
    roles = get(f"/guilds/{gid}/roles")
    team_role = {}
    owner_role_ids = set()
    for r in roles:
        name = r["name"].strip()
        for t in TEAMS:
            if name.lower() == t.lower():
                team_role[r["id"]] = t
        if any(w in name.lower() for w in OWNER_WORDS):
            owner_role_ids.add(r["id"])

    rosters = {t: [] for t in TEAMS}
    owners = {}
    for m in all_members(gid):
        if m["user"].get("bot"):
            continue
        mine = set(m.get("roles", []))
        name = display_name(m)
        for rid in mine:
            t = team_role.get(rid)
            if not t:
                continue
            if mine & owner_role_ids and t not in owners:
                owners[t] = name
            rosters[t].append(name)

    for t, names in rosters.items():
        names.sort(key=str.lower)
        if t in owners and owners[t] in names:
            names.remove(owners[t])
            names.insert(0, owners[t])

    data = {"rosters": rosters, "owners": owners}
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    if old and {"rosters": old.get("rosters"), "owners": old.get("owners")} == data:
        print("No roster changes.")
        return
    now = datetime.now(ZoneInfo("America/Chicago"))
    data["updated"] = now.strftime("%B %-d, %Y at %-I:%M %p")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("data.json updated:", {t: len(n) for t, n in rosters.items()})


if __name__ == "__main__":
    main()
