#!/usr/bin/env python3
"""Crée un post Jekyll par événement HackSXB à venir publié dans le Strapi d'Alsace Digitale.

Stdlib uniquement (Python >= 3.9). N'écrit que de nouveaux fichiers dans events/_posts/,
n'en modifie ni n'en supprime jamais.

  python3 scripts/sync_events.py [--dry-run] [--today AAAA-MM-JJ]
  python3 scripts/sync_events.py --self-test
"""
import argparse
import json
import re
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

API = ("https://alsace-digitale-cms.osc-fr1.scalingo.io/api/events"
       "?populate=eventTags&sort=startDate&pagination[pageSize]=100&filters[startDate][$gte]=")
POSTS = Path(__file__).resolve().parent.parent / "events" / "_posts"
PARIS = ZoneInfo("Europe/Paris")
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]

# Corps repris du post le plus récent (events/_posts/2026-11-27-hacksxb-2026-11-27.markdown)
BODY = """**HackSXB** est une soirée axée sur vos projets du moment, où on parle bidouille, hacking, projets du futur.

Vous pouvez au choix :

- partager vos connaissances

- travailler sur un projet qui vous tient à coeur

- demander de l'aide

Tout le monde est le/la bienvenu(e), sans distinction de genre ou d'orientation de système d'exploitation.

Une petite collation est prévue mais toute contribution à manger/boire est la bienvenue !

Rendez-vous sur notre serveur Discord : [https://discord.com/invite/3zKxVZG](https://discord.com/invite/3zKxVZG)
"""


def fetch_page(today, page, attempts=3):
    # Le serveur peut mettre ~60 s à se réveiller.
    for i in range(attempts):
        try:
            with urllib.request.urlopen(f"{API}{today}&pagination[page]={page}", timeout=120) as r:
                body = json.load(r)
            assert isinstance(body["data"], list)
            return body["data"], body["meta"]["pagination"]["pageCount"]
        except Exception as e:
            print(f"tentative {i + 1}/{attempts} échouée : {e}", file=sys.stderr)
            time.sleep(5)
    sys.exit("API Strapi injoignable : rien n'est écrit")


def fetch(today):
    events, page, count = [], 1, 1
    while page <= count:
        data, count = fetch_page(today, page)
        events += data
        page += 1
    return events


def is_hacksxb(ev):
    tags = [t.get("tag") for t in ev.get("eventTags") or []]
    return "hacking" in tags and (ev.get("title") or "").strip().lower().startswith("hacksxb")


def existing_event_dates(posts_dir):
    """{AAAA-MM-JJ: fichier} d'après le event_date de TOUS les posts (pas le nom de fichier)."""
    found = {}
    for f in sorted(posts_dir.glob("*.markdown")):
        m = re.search(r"^event_date:\s*['\"]?(\d{4}-\d{2}-\d{2})", f.read_text(encoding="utf-8"), re.M)
        if m:
            found.setdefault(m.group(1), f.name)
    return found


def event_info(d):
    jour = "1er" if d.day == 1 else str(d.day)
    return f"Le {JOURS[d.weekday()]} {jour} {MOIS[d.month - 1]}"


def paris_dt(start_date, start_time):
    """datetime localisé Europe/Paris (offset +0100 ou +0200 selon la date)."""
    return datetime.fromisoformat(f"{start_date}T{start_time[:8]}").replace(tzinfo=PARIS)


def render(ev, now):
    ev_dt = paris_dt(ev["startDate"], ev["startTime"])
    location = (ev.get("place") or "").split(",")[0].strip()
    # Strapi content lands raw in YAML and HTML: drop control chars and markup, always quote
    location = json.dumps(re.sub(r"[\x00-\x1f<>&]", "", location), ensure_ascii=False)
    fm = (
        "---\nlayout: post\ntitle: \"HackSXB\"\n"
        f"date: '{now:%Y-%m-%d %H:%M:%S %z}'\n"
        f"event_date: '{ev_dt:%Y-%m-%d %H:%M:%S %z}'\n"
        f"event_info: {event_info(ev_dt)}\n"
        f"event_location: {location}\n---\n\n\n"
    )
    return f"{ev['startDate']}-hacksxb-{ev['startDate']}.markdown", fm + BODY


def sync(events, posts_dir, now, dry_run):
    known = existing_event_dates(posts_dir)
    hack = sorted(filter(is_hacksxb, events), key=lambda e: e["startDate"])
    print(f"{len(events)} événement(s) à venir, {len(hack)} HackSXB")
    for ev in hack:
        day = ev["startDate"]
        if day in known:
            print(f"skip {day} : déjà présent ({known[day]})")
            continue
        if not ev.get("startTime"):
            print(f"skip {day} : startTime manquante")
            continue
        name, text = render(ev, now)
        known[day] = name  # deux événements Strapi le même jour : un seul post
        if dry_run:
            print(f"créerait {name}")
        else:
            try:
                with open(posts_dir / name, "x", encoding="utf-8") as f:
                    f.write(text)
                print(f"crée {name}")
            except FileExistsError:
                print(f"skip {day} : {name} existe déjà (event_date modifié ?)")


def self_test():
    ev = lambda title, tags: {"title": title, "eventTags": [{"tag": t} for t in tags]}
    assert is_hacksxb(ev("HackSXB", ["hacking", "communautés"]))
    assert is_hacksxb(ev("  hacksxb spécial", ["hacking"]))
    assert not is_hacksxb(ev("Epitech Summit 2026 - Workshop Capture The Flag", ["hacking"]))
    assert not is_hacksxb(ev("HackSXB", ["communautés"]))
    assert not is_hacksxb({"title": "HackSXB", "eventTags": None})

    assert event_info(datetime(2026, 11, 27)) == "Le vendredi 27 novembre"
    assert event_info(datetime(2027, 2, 1)) == "Le lundi 1er février"
    assert event_info(datetime(2027, 8, 6)) == "Le vendredi 6 août"

    assert f"{paris_dt('2026-11-27', '19:00:00'):%z}" == "+0100"
    assert f"{paris_dt('2026-07-10', '19:00:00'):%z}" == "+0200"
    assert f"{paris_dt('2027-03-26', '19:00:00'):%z}" == "+0100"  # veille du passage à l'heure d'été
    assert f"{paris_dt('2027-03-29', '19:00:00'):%z}" == "+0200"

    now = datetime(2026, 12, 6, 10, 0, tzinfo=PARIS)
    new = {"title": "HackSXB", "eventTags": [{"tag": "hacking"}], "startDate": "2027-01-29",
           "startTime": "19:00:00", "place": "Digital Village, 7 Cr des Cigarières, 67000 Strasbourg"}
    name, text = render(new, now)
    assert name == "2027-01-29-hacksxb-2027-01-29.markdown"
    assert "event_date: '2027-01-29 19:00:00 +0100'" in text
    assert 'event_location: "Digital Village"\n' in text and "event_info: Le vendredi 29 janvier\n" in text

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        # ancien post : nom de fichier = date de publication, event_date = autre jour
        (d / "2016-08-09-old.markdown").write_text("---\ntitle: x\nevent_date:   2016-06-24 19:00:00 +0200\n---\n")
        (d / "2026-11-24-x.markdown").write_text("---\nevent_date: '2026-11-27 19:00:00 +0200'\n---\nbody\n")
        assert existing_event_dates(d) == {"2016-06-24": "2016-08-09-old.markdown",
                                           "2026-11-27": "2026-11-24-x.markdown"}
        dup = dict(new, startDate="2016-06-24")  # même jour que l'ancien post, nom de fichier différent
        sync([dup, dup, new, new], d, now, dry_run=False)
        assert sorted(p.name for p in d.iterdir()) == [
            "2016-08-09-old.markdown", "2026-11-24-x.markdown", "2027-01-29-hacksxb-2027-01-29.markdown"]
        assert (d / "2026-11-24-x.markdown").read_text().endswith("body\n")  # jamais modifié
    print("self-test OK")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="n'écrit rien")
    ap.add_argument("--today", help="AAAA-MM-JJ, remplace la date du jour (tests)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        sys.exit(0)
    now = datetime.now(PARIS)
    today = a.today or f"{now:%Y-%m-%d}"
    sync(fetch(today), POSTS, now, a.dry_run)
