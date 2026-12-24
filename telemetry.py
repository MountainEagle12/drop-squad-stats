"""Opsummerer en kamps telemetri: healing og våbental for spillerne på jeres hold.

Telemetrien (10-15 MB pr. kamp) gemmes ikke. Kun opsummeringen gemmes i
data/telemetry/<kamp-id>.json, fordi PUBG sletter telemetrien efter 14 dage.
"""
import gzip
import json
import re
import urllib.request
from collections import defaultdict

NAME = re.compile(r"^(?:Item_Weapon_|Weap)?(.+?)(?:_C(?:_\d+)?)?$")
SKIP_DAMAGE = {"Damage_BlueZone", "Damage_DBNO", "Damage_Instant_Fall", "Damage_Drown", "Damage_Lava", "Damage_None"}


def weapon(raw):
    """'WeapHK416_C' og 'Item_Weapon_HK416_C' bliver begge til 'HK416'."""
    return NAME.match(raw or "").group(1) if raw else ""


def download(raw_match):
    asset = next((x for x in raw_match["included"] if x["type"] == "asset"), None)
    if not asset:
        return None
    req = urllib.request.Request(asset["attributes"]["URL"], headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
    try:
        body = gzip.decompress(body)
    except OSError:
        pass  # CDN'en sendte den ukomprimeret
    return json.loads(body)


def summarize(raw_match, events, players):
    """Tal for alle spillere på de hold, hvor mindst én af `players` var med."""
    inc = {x["id"]: x for x in raw_match["included"]}
    names = set()
    for ro in (x for x in raw_match["included"] if x["type"] == "roster"):
        members = [inc[p["id"]]["attributes"]["stats"]["name"] for p in ro["relationships"]["participants"]["data"]]
        if any(n in players for n in members):
            names.update(members)

    heal = defaultdict(float)
    w = defaultdict(lambda: defaultdict(lambda: {"skade": 0.0, "hits": set(), "hs": set(), "kills": 0, "knocks": 0, "skud": 0, "laengste": 0.0}))
    enemy = lambda a, v: a and v and a.get("name") in names and a["teamId"] != v["teamId"]

    for e in events:
        t = e["_T"]
        if t == "LogHeal":
            c = e["character"]
            if c["name"] in names:
                heal[c["name"]] += e["healAmount"]
        elif t == "LogPlayerAttack":
            a = e.get("attacker")
            if a and a["name"] in names and e.get("attackType") == "Weapon" and e["weapon"]["itemId"]:
                w[a["name"]][weapon(e["weapon"]["itemId"])]["skud"] += 1
        elif t == "LogPlayerTakeDamage":
            a, v = e.get("attacker"), e.get("victim")
            if enemy(a, v) and e["damageTypeCategory"] not in SKIP_DAMAGE and e["damage"] > 0:
                s = w[a["name"]][weapon(e["damageCauserName"])]
                s["skade"] += e["damage"]
                s["hits"].add(e["attackId"])
                if e["damageReason"] == "HeadShot":
                    s["hs"].add(e["attackId"])
        elif t == "LogPlayerMakeGroggy":
            a, v = e.get("attacker"), e.get("victim")
            if enemy(a, v):
                w[a["name"]][weapon(e["damageCauserName"])]["knocks"] += 1
        elif t == "LogPlayerKillV2":
            a, v = e.get("killer"), e.get("victim")
            if enemy(a, v):
                info = e.get("killerDamageInfo") or {}
                s = w[a["name"]][weapon(info.get("damageCauserName"))]
                s["kills"] += 1
                s["laengste"] = max(s["laengste"], (info.get("distance") or 0) / 100)

    out = {}
    for n in sorted(names):
        weapons = {}
        for k, s in w[n].items():
            if not k or k == "None":
                continue
            row = {"skade": round(s["skade"], 1), "hits": len(s["hits"]), "hs": len(s["hs"]), "kills": s["kills"],
                   "knocks": s["knocks"], "skud": s["skud"], "laengste": round(s["laengste"])}
            if any(row.values()):
                weapons[k] = row
        out[n] = {"heal": round(heal[n], 1), "weapons": weapons}
    return {"players": out}
