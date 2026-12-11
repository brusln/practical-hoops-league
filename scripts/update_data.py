"""Reads the team roles and the #scores channel from the league Discord
server and writes data.json for the website. Runs on GitHub Actions every 10 minutes.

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
    "Miami Heat", "Charlotte Hornets", "San Antonio Spurs",
    "Minnesota Timberwolves",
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


# ---------- Scores and stats from #scores ----------
SCORES_CHANNEL = os.environ.get("SCORES_CHANNEL", "scores")
# Only posts from members with a role containing one of these words count.
STAFF_WORDS = ["stats", "owner", "admin", "mod", "commissioner", "staff", "ref"]
NICK = {t: [t.lower(), t.split()[-1].lower()] for t in TEAMS}
NICK["Oklahoma City Thunder"] += ["okc"]
NICK["Los Angeles Lakers"] += ["la", "lal"]
NICK["Brooklyn Nets"] += ["bkn"]
NICK["Cleveland Cavaliers"] += ["cavs"]
NICK["Memphis Grizzlies"] += ["grizz"]
NICK["Sacramento Kings"] += ["sac"]
NICK["Indiana Pacers"] += ["ind"]
NICK["Orlando Magic"] += ["orl"]
NICK["Atlanta Hawks"] += ["atl"]
NICK["Denver Nuggets"] += ["den"]
NICK["Utah Jazz"] += ["uta"]
NICK["Boston Celtics"] += ["bos"]
NICK["Miami Heat"] += ["mia"]
NICK["Charlotte Hornets"] += ["cha"]
NICK["San Antonio Spurs"] += ["sas", "sa"]
NICK["Minnesota Timberwolves"] += ["min", "wolves", "twolves"]
FINAL = re.compile(r"^\W*final\W*\s*(.+?)\s+(\d+)\s*[-\u2013\u2014:]\s*(\d+)\s+(.+?)\W*$", re.I)
LINE = re.compile(r"^[\s\-*>\u2022]*(.+?)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$")
STATS = ["pts", "reb", "ast", "stl", "blk"]


def team_of(text):
    t = re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()
    for team, names in NICK.items():
        if t in names:
            return team
    return None


def parse_game(content):
    """Returns a game dict, or None if the post is not in the score format."""
    lines = [l.strip().strip("*_`") for l in content.splitlines() if l.strip()]
    if not lines:
        return None
    m = FINAL.match(lines[0])
    if not m:
        return None
    home, away = team_of(m.group(1)), team_of(m.group(4))
    if not home or not away or home == away:
        return None
    game = {"home": home, "away": away, "hs": int(m.group(2)),
            "as": int(m.group(3)), "players": []}
    current = None
    for line in lines[1:]:
        t = team_of(line.rstrip(":"))
        if t in (home, away):
            current = t
            continue
        pm = LINE.match(line)
        if pm and current:
            name = clean(pm.group(1))
            if name and readable(name):
                game["players"].append(
                    {"name": name, "team": current,
                     **{k: int(pm.group(i + 2)) for i, k in enumerate(STATS)}})
    return game


def all_messages(cid):
    msgs, before = [], None
    while True:
        q = f"/channels/{cid}/messages?limit=100" + (f"&before={before}" if before else "")
        page = get(q)
        msgs += page
        if len(page) < 100:
            return msgs
        before = page[-1]["id"]


def read_scores(gid, roles, members):
    staff_roles = {r["id"] for r in roles
                   if any(w in r["name"].lower() for w in STAFF_WORDS)}
    staff = {m["user"]["id"] for m in members if staff_roles & set(m.get("roles", []))}
    chans = [c for c in get(f"/guilds/{gid}/channels")
             if c.get("type") == 0 and SCORES_CHANNEL in c["name"].lower()]
    if not chans:
        print("No scores channel found.")
        return [], {}, []
    games = []
    for m in all_messages(chans[0]["id"]):
        if m["author"]["id"] not in staff:
            continue
        g = parse_game(m.get("content", ""))
        if g:
            g["date"] = m["timestamp"][:10]
            g["id"] = m["id"]
            games.append(g)
    games.sort(key=lambda g: int(g["id"]))
    rec, players = {}, {}
    for g in games:
        for team, pf, pa in ((g["home"], g["hs"], g["as"]), (g["away"], g["as"], g["hs"])):
            r = rec.setdefault(team, {"w": 0, "l": 0, "pf": 0, "pa": 0})
            r["w" if pf > pa else "l"] += 1
            r["pf"] += pf
            r["pa"] += pa
        for p in g["players"]:
            key = (p["name"].lower(), p["team"])
            s = players.setdefault(key, {"name": p["name"], "team": p["team"], "gp": 0,
                                          **{k: 0 for k in STATS}})
            s["gp"] += 1
            for k in STATS:
                s[k] += p[k]
    recent = [{k: g[k] for k in ("home", "away", "hs", "as", "date")} for g in games[-10:]][::-1]
    print(f"Games read: {len(games)}")
    return recent, rec, sorted(players.values(), key=lambda p: p["name"].lower())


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
    members = all_members(gid)
    for m in members:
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

    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    try:
        games, rec, players = read_scores(gid, roles, members)
    except Exception as e:  # keep rosters updating even if #scores can't be read
        print("Could not read scores:", e)
        old = old or {}
        games, rec, players = old.get("games", []), old.get("rec", {}), old.get("players", [])
    data = {"rosters": rosters, "owners": owners, "games": games, "rec": rec, "players": players}
    if old and {k: old.get(k) for k in data} == data:
        print("No changes.")
        return
    now = datetime.now(ZoneInfo("America/Chicago"))
    data["updated"] = now.strftime("%B %-d, %Y at %-I:%M %p")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("data.json updated:", {t: len(n) for t, n in rosters.items()}, "games:", len(games))


if __name__ == "__main__":
    main()
