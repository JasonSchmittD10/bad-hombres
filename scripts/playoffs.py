#!/usr/bin/env python3
"""The playoffs (weeks 15-17): bracket, checks, images and posts, on their own track.

    scripts/playoffs.py sync              # the open round from Yahoo -> data/playoffs.json, and
                                          # week.json's nextGame from ESPN's schedule
    scripts/playoffs.py show              # the bracket in plain text: who won, who plays next
    scripts/playoffs.py facts             # the writer's brief: seeds, series, earlier meetings, players
    scripts/playoffs.py lock "A over B" ["quote"]   # record Pastor Wes's lock for the open round
    scripts/playoffs.py grade             # grade his lock for the last finished round, bump his record
    scripts/playoffs.py watch             # Sunday night: what's decided and who needs what, bracket only
    scripts/playoffs.py render preview|recap [--out DIR]   # the Instagram slides
    scripts/playoffs.py post thread preview|recap          # the article to the group chat, in full
    scripts/playoffs.py post ig preview|recap              # the carousel
    scripts/playoffs.py post watch FILE                    # the Monday Night Watch
    scripts/playoffs.py check [--posted KEY ...]           # run before every push, with check.py
    scripts/playoffs.py places            # 1st to 12th as manager codes, once the final is played
    DRY_RUN=1 scripts/playoffs.py post …  # print it, send nothing

Why separate: the regular season's scripts refuse anything but six matchups and twelve
managers, and that guard is worth keeping. data/week.json stays on Week 14, final, all
through the playoffs; only its nextGame moves. The posting itself goes through
thread-post.py and ig-post.py, so the once-only ledger and their guards still apply.

By-laws, section 12: seeds 1 and 2 get byes; week 15 is 3v6 and 4v5; the bracket reseeds, so
in week 16 the top seed left plays the lowest; a tied game goes to the higher seed. Yahoo's
consolation games are ignored: places 7-12 are the regular-season order.

"The open round" is the first one that isn't final. Every game Yahoo returns is checked
against the pairings these rules give; if they disagree, sync refuses and writes nothing.
"""
import datetime, importlib.util, json, re, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from bh_league import series  # noqa: E402

FILE = ROOT / "data" / "playoffs.json"
ROUNDS = {15: "First Round", 16: "Semifinals", 17: "Championship"}
LABELS = {"QF": "First Round", "SF": "Semifinal", "3rd": "Third Place", "Final": "The Championship"}
WATCH_LIMIT = 888

def die(msg): print("playoffs: " + msg, file=sys.stderr); sys.exit(1)
def load(rel): return json.loads((ROOT / rel).read_text())
def dump(path, obj, indent=1): path.write_text(json.dumps(obj, indent=indent, ensure_ascii=False) + "\n")
def now(): return datetime.datetime.now().astimezone().replace(microsecond=0)

def module(name):
    """A sibling script with a hyphen in its name, as a module."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / (name + ".py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

# ---------------------------------------------------------------- the rules
def seeds():
    """Regular-season order, the site's sort: wins (ties half), then points for."""
    s = load("data/season.json")
    if any(t["w"] + t["l"] + t.get("tie", 0) != 14 for t in s["teams"]): die("season.json isn't the final 14-week standings")
    ts = sorted(s["teams"], key=lambda t: (-(t["w"] + t.get("tie", 0) / 2), -t["pf"]))
    return {t["m"]: i for i, t in enumerate(ts, 1)}

def winner(g):
    """Higher score; a tie goes to the higher seed (by-laws 12.4)."""
    a, b = g["a"], g["b"]
    if a["s"] == b["s"]: return min((a, b), key=lambda t: t["seed"])["m"]
    return (a if a["s"] > b["s"] else b)["m"]

def loser(g): return g["b"]["m"] if winner(g) == g["a"]["m"] else g["a"]["m"]

def pairings(week, rounds, sd):
    """[(label, higher seed, lower seed)] for a week, from the results before it; None until they're in."""
    by = {v: k for k, v in sd.items()}
    if week == 15: return [("QF", by[3], by[6]), ("QF", by[4], by[5])]
    prev = rounds.get(week - 1)
    if not prev or prev["status"] != "final": return None
    seeded = lambda ms: sorted(ms, key=sd.get)
    if week == 16:
        won = seeded(winner(g) for g in prev["games"])
        lost = seeded(loser(g) for g in prev["games"])
        return [("SF", by[1], won[1]), ("SF", by[2], won[0]), ("5th", lost[0], lost[1])]
    semis = [g for g in prev["games"] if g["label"] == "SF"]
    return [("Final", *seeded(winner(g) for g in semis)), ("3rd", *seeded(loser(g) for g in semis))]

# ---------------------------------------------------------------- the file
def read():
    if not FILE.exists(): die("no data/playoffs.json — run  scripts/playoffs.py sync  first")
    return json.loads(FILE.read_text())

def rounds_of(d): return {r["week"]: r for r in d["rounds"]}
def bracket_games(r): return [g for g in r["games"] if g["label"] != "5th"]
def open_round(d): return next((r for r in d["rounds"] if r["status"] != "final" and r["games"]), None)
def last_final(d):
    done = [r for r in d["rounds"] if r["status"] == "final"]
    return done[-1] if done else None

def blank(sd):
    return {"season": 2026, "updated": None, "seeds": {m: s for m, s in sorted(sd.items(), key=lambda x: x[1]) if s <= 6},
            "rounds": [{"week": w, "name": n, "status": "waiting", "games": []} for w, n in ROUNDS.items()], "champion": None}

def set_games(d, sd):
    """Fill in the pairings of any round whose field is now known and hasn't been synced yet."""
    rs, names = rounds_of(d), {t["m"]: t["t"] for t in load("data/season.json")["teams"]}
    for w in ROUNDS:
        if rs[w]["games"]: continue
        pr = pairings(w, rs, sd)
        if pr: rs[w]["games"] = [{"label": lab, "a": {"m": a, "t": names[a], "seed": sd[a]}, "b": {"m": b, "t": names[b], "seed": sd[b]}} for lab, a, b in pr]
        if pr: rs[w]["status"] = "preseason"

def merge(d, api, sd):
    """Put one week of Yahoo's scoreboard into the bracket. Refuses a pairing the rules don't give."""
    w, rs = api["week"], rounds_of(d)
    if w not in rs: die("Yahoo answered week %s, which isn't a playoff week" % w)
    sides = {frozenset((m["a"]["m"], m["b"]["m"])): {m["a"]["m"]: m["a"], m["b"]["m"]: m["b"]} for m in api["matchups"]}
    want = pairings(w, rs, sd)
    if want is None: die("week %d's field isn't set yet: week %d isn't final" % (w, w - 1))
    games = []
    for lab, a, b in want:
        got = sides.get(frozenset((a, b)))
        if not got:
            die("by the by-laws week %d should have %s vs %s (%s), but Yahoo has: %s" % (
                w, a, b, lab, ", ".join(" vs ".join(sorted(k)) for k in sides)))
        g = {"label": lab}
        for side, m in (("a", a), ("b", b)):
            t = got[m]
            g[side] = {"m": m, "t": t.get("t") or "", "seed": sd[m], "s": round(float(t.get("s") or 0), 2), "p": round(float(t.get("p") or 0), 2)}
        if api["status"] == "final": g["winner"] = winner(g)
        games.append(g)
    rs[w].update(status=api["status"], games=games)
    if w == 17 and api["status"] == "final": d["champion"] = games[0]["winner"]
    set_games(d, sd)

def espn(week):
    url = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?week=%d&seasontype=2&dates=2026" % week
    with urllib.request.urlopen(url, timeout=60) as r: return json.loads(r.read())["events"]

def next_nfl_game(weeks=(15, 16, 17, 18)):
    """The next NFL game with a real kickoff time, in week.json's nextGame shape; None if there isn't one."""
    for wk in weeks:
        upcoming = []
        for e in espn(wk):
            c = e["competitions"][0]
            ko = datetime.datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone()
            if ko <= now() or not c.get("timeValid", True): continue
            ab = {t["homeAway"]: t["team"]["abbreviation"] for t in c["competitors"]}
            tv = [n for b in c.get("broadcasts", []) for n in b.get("names", [])]
            upcoming.append((ko, ab, tv))
        if upcoming:
            ko, ab, tv = min(upcoming, key=lambda x: x[0])
            g = {"away": ab["away"], "home": ab["home"], "kickoff": ko.replace(microsecond=0).isoformat(),
                 "label": ko.strftime("%A, %b ") + str(ko.day) + " at " + ko.strftime("%I:%M %p").lstrip("0") + " ET"}
            if tv: g["network"] = tv[0]
            return g
    return None

def sync():
    sd = seeds()
    d = json.loads(FILE.read_text()) if FILE.exists() else blank(sd)
    if not d["rounds"][0]["games"]: set_games(d, sd)
    r = open_round(d)
    if r:
        sy = module("sync")
        api = sy.fetch(r["week"])
        if api.get("week") != r["week"]: die("asked Yahoo for week %s, got week %s" % (r["week"], api.get("week")))
        stray = {m for mu in api["matchups"] for m in (mu["a"]["m"], mu["b"]["m"])} - sy.MANAGERS
        if stray: die("the API named managers the league doesn't have: %s" % sorted(stray))
        merge(d, api, sd)
    d["updated"] = now().isoformat()
    # the countdowns on the site and check.py both need the next NFL game, not one already played
    w = load("data/week.json")
    try: ng = next_nfl_game()
    except Exception as e:
        print("note: ESPN's schedule didn't answer (%s); nextGame is hidden until the next sync" % e); ng = None
    old = w.get("nextGame")
    if not ng and old and datetime.datetime.fromisoformat(old["kickoff"]) > now(): ng = old
    w["nextGame"] = ng
    dump(FILE, d); dump(ROOT / "data" / "week.json", w)
    show(d)
    print("next NFL game: %s" % ("%s at %s, %s" % (ng["away"], ng["home"], ng["label"]) if ng else "none"))

def line(g, st):
    a, b = g["a"], g["b"]
    score = " %.2f-%.2f" % (a["s"], b["s"]) if st in ("live", "final") else " (proj %.2f-%.2f)" % (a["p"], b["p"]) if a.get("p") else ""
    return "%-6s (%d) %s vs (%d) %s%s%s" % (g["label"], a["seed"], a["m"], b["seed"], b["m"], score, "  -> " + g["winner"] if g.get("winner") else "")

def show(d):
    for r in d["rounds"]:
        print("Week %d, %s: %s" % (r["week"], r["name"], r["status"]))
        for g in r["games"]: print("   " + line(g, r["status"]))
    if d.get("champion"): print("CHAMPION: " + d["champion"])

# ---------------------------------------------------------------- the writer's brief
def facts(d):
    show(d)
    rec = load("data/record.json"); M = rec["managers"]
    for r in [x for x in (last_final(d), open_round(d)) if x]:
        print("\n=== Week %d, %s (%s) ===" % (r["week"], r["name"], r["status"]))
        for g in r["games"]:
            a, b = g["a"]["m"], g["b"]["m"]
            print("\n%s: (%d) %s vs (%d) %s" % (g["label"], g["a"]["seed"], a, g["b"]["seed"], b))
            print("   all-time, regular season and playoffs, through the last record update: %s" % series(a, b))
            meets = ["week %d: %s %.2f, %s %.2f" % (i, M[x], s, M[y], q) for i, wk in enumerate(rec["weeks"]["2026"], 1)
                     for x, s, y, q in wk if {M[x], M[y]} == {a, b}]
            print("   this season: " + ("; ".join(meets) or "never met"))
            past = ["%s %s: %s %.2f, %s %.2f" % (y, lab, M[x], s, M[z], q) for y, gs in rec["playoffs"].items()
                    for x, s, z, q, lab in gs if {M[x], M[z]} == {a, b}]
            print("   playoff meetings: " + ("; ".join(past) or "none since 2021"))
            for m in (a, b):
                code = next(k for k, v in M.items() if v == m)
                fin = ", ".join("%s: %d" % (y, p.index(code) + 1) for y, p in sorted(rec["place"].items()))
                print("   %s finishes — %s" % (m, fin))
        if r["status"] == "final":
            print(); lineups(r)
    v = load("data/voices.json")["wes"]
    print("\nWes's record: %d-%d; his last locks: %s" % (v["record"]["w"], v["record"]["l"],
          ", ".join("wk %s %s %s" % (l["week"], l["pick"], l["result"] or "open") for l in v["locks"][-3:])))

def lineup(team_key, week):
    """[(slot, player, points)] for one team's week, through the site's read-only Yahoo gateway."""
    url = "https://bad-hombres.vercel.app/api/yahoo?path=team/%s/roster;week=%d/players/stats;type=week;week=%d" % (team_key, week, week)
    with urllib.request.urlopen(url, timeout=60) as r: doc = json.loads(r.read())
    def find(node, key):
        """Every value stored under key, anywhere below node."""
        if isinstance(node, dict):
            for k, v in node.items():
                if k == key: yield v
                else: yield from find(v, key)
        elif isinstance(node, list):
            for v in node: yield from find(v, key)
    out = []
    for pl in find(doc, "player"):
        name = next(find(pl, "full"), "?")
        slot = next((x["position"] for sp in find(pl, "selected_position") for x in (sp if isinstance(sp, list) else [sp]) if "position" in x), "?")
        pts = next((x.get("total") for x in find(pl, "player_points")), None)
        out.append((slot, name, float(pts or 0)))
    return out

def lineups(r):
    arc = load("data/archive/2026.json"); M = load("data/record.json")["managers"]
    key = {M[t["m"]]: t["key"] for t in arc["teams"].values()}
    for g in bracket_games(r):
        for s in ("a", "b"):
            m = g[s]["m"]
            try: ps = lineup(key[m], r["week"])
            except Exception as e: print("   %s: lineup unavailable (%s)" % (m, e)); continue
            show_ = lambda keep: ", ".join("%s %s %.2f" % p for p in ps if (p[0] not in ("BN", "IR")) == keep)
            print("   %s started: %s\n   %s bench: %s" % (m, show_(True), m, show_(False)))

# ---------------------------------------------------------------- Pastor Wes
def set_lock(d, pick, quote=None):
    r = open_round(d)
    if not r: die("no open round to lock")
    if r["status"] != "preseason": die("week %d has kicked off; too late for a lock" % r["week"])
    m = re.fullmatch(r"(\w+) over (\w+)", pick)
    if not m or not any({g["a"]["m"], g["b"]["m"]} == set(m.groups()) for g in bracket_games(r)):
        die("%r isn't one of week %d's bracket games" % (pick, r["week"]))
    p = ROOT / "data" / "voices.json"; v = json.loads(p.read_text()); locks = v["wes"]["locks"]
    have = next((l for l in locks if l["week"] == r["week"]), None)
    if have and have["pick"] != pick: die("week %d's lock is already %r — never re-pick" % (r["week"], have["pick"]))
    if not have: have = {"week": r["week"], "pick": pick, "result": None}; locks.append(have)
    if quote: have["quote"] = quote
    dump(p, v, 2); print("lock: week %d, %s" % (r["week"], pick))

def grade(d):
    r = last_final(d)
    if not r: die("no finished round to grade")
    p = ROOT / "data" / "voices.json"; v = json.loads(p.read_text()); wes = v["wes"]
    l = next((x for x in wes["locks"] if x["week"] == r["week"]), None)
    if not l: print("no lock for week %d" % r["week"]); return
    if l["result"]: print("already graded: %s %s, %d-%d" % (l["pick"], l["result"], wes["record"]["w"], wes["record"]["l"])); return
    a, b = re.fullmatch(r"(\w+) over (\w+)", l["pick"]).groups()
    g = next(g for g in r["games"] if {g["a"]["m"], g["b"]["m"]} == {a, b})
    l["result"] = "W" if g["winner"] == a else "L"
    wes["record"][l["result"].lower()] += 1
    dump(p, v, 2); print("graded: %s %s, %d-%d" % (l["pick"], l["result"], wes["record"]["w"], wes["record"]["l"]))

# ---------------------------------------------------------------- Sunday night
def watch(d):
    r = open_round(d)
    if not r or r["status"] != "live": print("NOTHING LIVE: the open round is %s" % (r["status"] if r else "over")); return
    mw = module("mnf-watch"); b = mw.brief(mw.fetch())
    if b["week"] != r["week"]: die("Yahoo is on week %s, the bracket is on week %s" % (b["week"], r["week"]))
    pairs = {frozenset((g["a"]["m"], g["b"]["m"])): g["label"] for g in bracket_games(r)}
    b["matchups"] = [m for m in b["matchups"] if frozenset((m["lead"], m["trail"])) in pairs]
    if len(b["matchups"]) != len(pairs): die("found %d of the round's %d games on Yahoo's board" % (len(b["matchups"]), len(pairs)))
    for m in b["matchups"]: print("%s: %s vs %s" % (pairs[frozenset((m["lead"], m["trail"]))], m["lead"], m["trail"]))
    mw.show(b)
    print("\nUNDECIDED GAMES: %d" % sum(not m["settled"] for m in b["matchups"]))

# ---------------------------------------------------------------- images
CSS = """
.bx{flex:1;display:flex;flex-direction:column;justify-content:center;gap:30px;padding:14px 0}
.bx h1{font-size:96px}.bx h1 em{font-style:normal;color:var(--red)}
.bx .rd{display:flex;flex-direction:column;gap:12px}
.bx .rl{display:flex;justify-content:space-between;font-size:22px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.bx .rl b{color:#fff}.bx .rl.on b{color:var(--gold)}
.bx .gs{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.bx .g{background:var(--panel);border:2px solid var(--line);border-radius:18px;padding:12px 18px}
.bx .g.gold{border-color:var(--gold)}
.bx .gl{font-size:17px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);margin-bottom:6px}
.bx .tm{display:grid;grid-template-columns:30px 56px 1fr auto;align-items:center;column-gap:12px;height:72px;font-size:33px;font-weight:700}
.bx .tm i{font-style:normal;font-size:22px;color:var(--muted);text-align:center}
.bx .tm img{width:56px;height:56px;border-radius:50%;background:#d7d7d7;object-fit:cover}
.bx .tm span:last-child{font-variant-numeric:tabular-nums;font-size:28px}
.bx .tm.out{opacity:.45}.bx .tm.in img{box-shadow:0 0 0 4px var(--red)}
.bx .tm.tbd{color:var(--muted);font-weight:400;font-size:25px;grid-template-columns:30px 1fr}
"""

def slots(d, r):
    """A round's cards: its games, or who's waiting while the field isn't set. [(label, side, side)], a
    side being a team dict or a string."""
    if r["games"]: return [(g["label"], g["a"], g["b"], g.get("winner")) for g in bracket_games(r)]
    names = {t["m"]: t["t"] for t in load("data/season.json")["teams"]}; by = {v: k for k, v in d["seeds"].items()}
    if r["week"] == 16:
        one, two = ({"m": by[s], "t": names[by[s]], "seed": s} for s in (1, 2))
        return [("SF", one, "Lowest seed left", None), ("SF", two, "Highest seed left", None)]
    return [("Final", "Semifinal winner", "Semifinal winner", None), ("3rd", "Semifinal loser", "Semifinal loser", None)]

def bracket_slide(sr, d, week):
    cur = open_round(d)
    out = ""
    for r in d["rounds"]:
        cards = ""
        for lab, a, b, win in slots(d, r):
            rows = ""
            for t in (a, b):
                if isinstance(t, str): rows += '<div class="tm tbd"><i>–</i><span>%s</span></div>' % sr.esc(t); continue
                cls = "" if not win else " in" if win == t["m"] else " out"
                pts = sr.fmt(t["s"]) if r["status"] in ("live", "final") else ""
                rows += '<div class="tm%s"><i>%d</i><img src="%s" alt=""><span>%s</span><span>%s</span></div>' % (cls, t["seed"], sr.face(t["m"]), sr.esc(t["m"]), pts)
            cards += '<div class="g%s"><div class="gl">%s</div>%s</div>' % (" gold" if lab == "Final" else "", sr.esc(LABELS[lab]), rows)
        out += '<div class="rd"><div class="rl%s"><b>%s</b><span>Week %d</span></div><div class="gs">%s</div></div>' % (
            " on" if cur is r else "", sr.esc(r["name"]), r["week"], cards)
    title = "%s <em>Wins It All</em>" % sr.esc(d["champion"]) if d.get("champion") else "The <em>Bracket</em>"
    return sr.frame(week, '<div class="bx"><h1 class="disp">%s</h1>%s</div>' % (title, out))

def slug(week, kind): return "playoffs-w%d-%s" % (week, kind)

def target(d, kind):
    r = open_round(d) if kind == "preview" else last_final(d)
    if not r: die("no round to %s" % kind)
    if kind == "preview" and r["status"] != "preseason": die("week %d has kicked off — no preview" % r["week"])
    return r

def render(d, kind, out=None):
    r = target(d, kind); week = r["week"]; games = bracket_games(r)
    if any(not isinstance(g[s].get("p"), (int, float)) for g in games for s in ("a", "b")): die("week %d hasn't been synced from Yahoo — run sync" % week)
    sr = module("social-render"); sr.CSS += CSS
    slides = []
    if kind == "preview":
        slides.append(bracket_slide(sr, d, week))
        for g in sorted(games, key=lambda g: g["label"] != "Final"):
            slides.append(sr.matchup(week, {"a": g["a"], "b": g["b"]}, LABELS[g["label"]], gotw=g["label"] == "Final"))
        v = load("data/voices.json")["wes"]
        lock = next((l for l in v["locks"] if l["week"] == week and l["result"] is None), None)
        if lock: slides.append(sr.wes_lock(week, lock, v["record"], [{"a": g["a"], "b": g["b"]} for g in games]))
    else:
        teams = sorted((g[s] for g in games for s in ("a", "b")), key=lambda t: t["s"])
        if teams[0]["s"] == teams[1]["s"] or teams[-1]["s"] == teams[-2]["s"]: die("a tie for high or low score — decide the award by hand")
        slides.append(sr.scoreboard(week, games))
        if d.get("champion"):
            champ = next(t for t in teams if t["m"] == d["champion"] and t in (games[0]["a"], games[0]["b"]))
            slides.insert(0, sr.award_card(week, champ, "Champion", "of the Bad Hombres"))
        slides.append(sr.award_card(week, teams[-1], "Big Dick", "of the Week"))
        slides.append(sr.award_card(week, teams[0], "Little Bitch", "of the Week", loser=True))
        slides.append(bracket_slide(sr, d, week))
    folder = Path(out).resolve() if out else ROOT / "social" / ("stats-" + slug(week, kind))
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("slide-*.jpg"): old.unlink()
    for i, h in enumerate(slides, 1): sr.shoot(sr.page(h, False), folder / ("slide-%d.jpg" % i))
    # ig-post.py's carousel reads this: who the post is about is who it tags
    tag = [] if kind == "preview" else list(dict.fromkeys(([d["champion"]] if d.get("champion") else []) + [teams[-1]["m"], teams[0]["m"]]))
    dump(folder / "spec.json", {"slug": slug(week, kind), "label": "Playoffs", "tag": tag})
    print("caption goes in %s" % (folder / "caption.txt"))

# ---------------------------------------------------------------- posts
def kicked_off(r):
    """True once the round's first NFL game has started, whatever the file says."""
    ks = [datetime.datetime.fromisoformat(e["date"].replace("Z", "+00:00")) for e in espn(r["week"])]
    return now() >= min(ks)

def post(d, a):
    where, kind = (a + ["", ""])[:2]
    if where == "watch":
        r = open_round(d)
        if not r or r["status"] != "live": print("skip: no round is live"); return
        tp = module("thread-post"); body = Path(kind).read_text().strip()
        if not body: die("the message file is empty")
        w = tp.masthead_writer("watch")
        if not body.endswith(w): body += "\n\n— " + w
        if len(body) > WATCH_LIMIT: die("%d characters; the Watch's ceiling is %d" % (len(body), WATCH_LIMIT))
        tp.run("mnf-w%d" % r["week"], [("text", body)]); return
    if where not in ("thread", "ig") or kind not in ("preview", "recap"): sys.exit(__doc__)
    r = target(d, kind); week = r["week"]
    if kind == "preview" and kicked_off(r): print("skip: week %d has kicked off — too late for the preview" % week); return
    folder = ROOT / "social" / ("stats-" + slug(week, kind))
    if where == "ig":
        ig = module("ig-post"); sys.argv = ["ig-post.py", "stats", slug(week, kind)]; ig.main(); return
    tp = module("thread-post")
    title, parts, writer = tp.article("week-%d-%s" % (week, kind))
    msgs = [("text", m) for m in tp.messages("Playoffs, Week %d %s" % (week, kind.capitalize()), title, parts, writer)]
    if kind == "recap":                                  # then the bracket, always the last slide
        imgs = sorted(folder.glob("slide-*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
        if not imgs: print("skip: the bracket isn't rendered — run  render recap  first"); return
        msgs.append(("image", imgs[-1]))
    tp.run("opener-w%d" % week if kind == "preview" else "recap-/story/week-%d-recap/" % week, msgs)

# ---------------------------------------------------------------- checks and places
def check(d, posted):
    bad, sd = [], seeds()
    if d["seeds"] != {m: s for m, s in sd.items() if s <= 6}: bad.append("the seeds don't match season.json")
    rs = rounds_of(d)
    if sorted(rs) != sorted(ROUNDS): bad.append("rounds are %s" % sorted(rs))
    for w, r in sorted(rs.items()):
        if r["status"] not in ("waiting", "preseason", "live", "final"): bad.append("week %d status is %r" % (w, r["status"]))
        want = pairings(w, rs, sd)
        if [(g["label"], g["a"]["m"], g["b"]["m"]) for g in r["games"]] != (want or []): bad.append("week %d's games aren't the ones the by-laws give" % w)
        for g in r["games"]:
            if r["status"] == "final" and g.get("winner") != winner(g): bad.append("week %d: %s vs %s has the wrong winner" % (w, g["a"]["m"], g["b"]["m"]))
            if r["status"] != "final" and g.get("winner"): bad.append("week %d isn't final but has a winner" % w)
    won = next((g["winner"] for g in rs[17]["games"] if g["label"] == "Final" and g.get("winner")), None)
    if d.get("champion") != won: bad.append("champion is %r, the final says %r" % (d.get("champion"), won))
    w = load("data/week.json")
    if (w["week"], w["status"]) != (14, "final"): bad.append("week.json is on week %s %s; it stays on week 14 final all playoffs" % (w["week"], w["status"]))
    if posted:
        led = json.loads(module("thread-post").STATE.read_text())
        bad += ["ledger: %s is NOT recorded" % k for k in posted if k not in led]
    for b in bad: print("FAIL: " + b)
    if bad: sys.exit(1)
    print("ok — playoffs.json%s" % (", ledger" if posted else ""))

def places(d):
    """Twelve codes, best first: the bracket decides 1-6, the regular season 7-12."""
    if not d.get("champion"): die("the championship isn't final")
    code = {v: k for k, v in load("data/record.json")["managers"].items()}; rs = rounds_of(d); out = []
    for w, lab in ((17, "Final"), (17, "3rd"), (16, "5th")):
        g = next(g for g in rs[w]["games"] if g["label"] == lab); out += [winner(g), loser(g)]
    sd = seeds(); out += sorted((m for m in sd if sd[m] > 6), key=sd.get)
    if len(set(out)) != 12: die("places came out wrong: %s" % out)
    return [code[m] for m in out]

def record_games(d):
    """The bracket in record.json's "playoffs" shape: [code, score, code, score, label]."""
    code = {v: k for k, v in load("data/record.json")["managers"].items()}
    return [[code[g["a"]["m"]], g["a"]["s"], code[g["b"]["m"]], g["b"]["s"], g["label"]]
            for r in d["rounds"] for g in sorted(r["games"], key=lambda g: ("QF", "SF", "5th", "3rd", "Final").index(g["label"]))]

def bracket_text(d):
    """The bracket in record.json's "bracket" shape, for the Record Book's season page."""
    names = {t["m"]: t["t"] for t in load("data/season.json")["teams"]}; rs = rounds_of(d)
    def won(g):
        w = g["winner"]; hi, lo = (g["a"], g["b"]) if g["a"]["m"] == w else (g["b"], g["a"])
        return "(%d) %s %.2f def. (%d) %s %.2f" % (hi["seed"], hi["m"], hi["s"], lo["seed"], lo["m"], lo["s"])
    pick = lambda w, lab: "  \u00b7  ".join(won(g) for g in rs[w]["games"] if g["label"] == lab)
    return "\n".join(["Seeds: " + ", ".join("(%d) %s-%s%s" % (s, names[m], m, " *bye*" if s <= 2 else "") for m, s in sorted(d["seeds"].items(), key=lambda x: x[1]))]
        + ["- **%s (Wk%d):** %s" % (h, w, pick(w, lab)) for h, w, lab in (("QF", 15, "QF"), ("Semis", 16, "SF"), ("5th-place", 16, "5th"), ("3rd-place", 17, "3rd"), ("CHAMPIONSHIP", 17, "Final"))])

def main():
    a = sys.argv[1:]; cmd = a[0] if a else ""
    if cmd == "sync": sync()
    elif cmd == "show": show(read())
    elif cmd == "facts": facts(read())
    elif cmd == "lock" and len(a) > 1: set_lock(read(), a[1], a[2] if len(a) > 2 else None)
    elif cmd == "grade": grade(read())
    elif cmd == "watch": watch(read())
    elif cmd == "render" and len(a) > 1 and a[1] in ("preview", "recap"): render(read(), a[1], a[a.index("--out") + 1] if "--out" in a else None)
    elif cmd == "post": post(read(), a[1:])
    elif cmd == "check": check(read(), a[a.index("--posted") + 1:] if "--posted" in a else [])
    elif cmd == "places": print(",".join(places(read())))
    else: sys.exit(__doc__)

if __name__ == "__main__":
    main()
