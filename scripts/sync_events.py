#!/usr/bin/env python3
"""Crée un post Jekyll par événement HackSXB à venir publié dans le Strapi d'Alsace Digitale.

Stdlib uniquement (Python >= 3.9). N'écrit que de nouveaux fichiers dans events/_posts/,
n'en modifie ni n'en supprime jamais.

  python3 scripts/sync_events.py [--dry-run] [--today AAAA-MM-JJ]
  python3 scripts/sync_events.py --self-test
"""
import argparse
import html
import json
import re
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

API = ("https://alsace-digitale-cms.osc-fr1.scalingo.io/api/events"
       "?populate[eventTags]=*&populate[inscription]=*&sort=startDate&pagination[pageSize]=100&filters[startDate][$gte]=")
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


def safe_url(url):
    """URL http(s) ou mailto encodée, sinon None (contenu Strapi non fiable)."""
    url = url.strip() if isinstance(url, str) else ""
    if not re.match(r"(https?://|mailto:)", url, re.I):
        return None
    return quote(url, safe=":/?#@!$&'*+,;=%~-._")


def inline(nodes):
    """Nœuds inline Strapi Blocks -> Markdown, HTML échappé ; types inconnus : on garde leur texte."""
    out = ""
    for n in nodes if isinstance(nodes, list) else []:
        if not isinstance(n, dict):
            continue
        if n.get("type") == "text":
            # accolades en entités : ni Liquid ({{ }}, {% %}) ni attribut kramdown ({: …})
            t = html.escape(str(n.get("text", "")), quote=False).replace("{", "&#123;").replace("}", "&#125;")
            t = t.replace("\n", "  \n")
            t = re.sub(r"([\\`*_\[\]])", r"\\\1", t)
            core = t.strip()
            mark = ("**" if n.get("bold") else "") + ("*" if n.get("italic") else "")
            out += t.replace(core, mark + core + mark[::-1], 1) if core else t
        elif n.get("type") == "link":
            text, url = inline(n.get("children")), safe_url(n.get("url"))
            out += f"[{text}]({url})" if url and text.strip() else text
        else:
            out += inline(n.get("children"))
    return out


def line(nodes):
    """inline() sans que le texte ne devienne un titre, une citation ou une liste."""
    s = re.sub(r"(?m)^([#>+-])", r"\\\1", inline(nodes))
    return re.sub(r"(?m)^(\d+)([.)])", r"\1\\\2", s).strip()


def blocks_to_markdown(blocks):
    """Description Strapi Blocks -> Markdown ('' si rien d'affichable)."""
    out = []
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        kids = b.get("children")
        if b.get("type") == "list":
            ordered = b.get("format") == "ordered"
            items = [line(i.get("children")) for i in kids if isinstance(i, dict)] if isinstance(kids, list) else []
            text = "\n".join(f"{n}. {t}" if ordered else f"- {t}" for n, t in enumerate(filter(None, items), 1))
        elif b.get("type") == "heading":
            text = line(kids)
            text = "#" * min(max(b.get("level") or 3, 3), 6) + " " + text if text else ""
        elif b.get("type") == "image":
            img = b.get("image") if isinstance(b.get("image"), dict) else {}
            url = safe_url(img.get("url")) or ""
            alt = re.sub(r"[\[\]{}<>&\\]", "", str(img.get("alternativeText") or ""))
            text = f"![{alt}]({url})" if url.lower().startswith("https://") else ""
        elif b.get("type") == "quote":
            text = line(kids)
            text = "> " + text if text else ""
        else:
            text = line(kids)
        if text:
            out.append(text)
    return "\n\n".join(out)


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


def pick_registration(ev):
    """URL http(s) d'inscription : HelloAsso en priorité, sinon la première."""
    urls = [u for i in ev.get("inscription") or [] if isinstance(i, dict)
            for u in [safe_url(i.get("url"))] if u and u.lower().startswith("http")]
    return next((u for u in urls if re.match(r"https?://(www\.)?helloasso\.com/", u, re.I)), urls[0] if urls else None)


def update_registration(path, url, dry_run):
    """Seul champ mis à jour après création, et seulement dans un post marqué source: strapi."""
    text = path.read_text(encoding="utf-8")
    head, sep, rest = text.partition("\n---\n")  # front matter = avant le second ---
    if not url or not re.search(r"^source: strapi$", head, re.M):
        return False
    new = f"event_registration: {json.dumps(url)}"
    if re.search(r"^event_registration:.*$", head, re.M):
        head2 = re.sub(r"^event_registration:.*$", lambda _: new, head, count=1, flags=re.M)
    else:
        head2 = head + "\n" + new
    if head2 == head:
        return False
    if not dry_run:
        path.write_text(head2 + sep + rest, encoding="utf-8")
    return True


def render(ev, now):
    ev_dt = paris_dt(ev["startDate"], ev["startTime"])
    location = (ev.get("place") or "").split(",")[0].strip()
    # Strapi content lands raw in YAML and HTML: drop control chars and markup, always quote
    location = json.dumps(re.sub(r"[\x00-\x1f<>&]", "", location), ensure_ascii=False)
    registration = pick_registration(ev)
    fm = (
        "---\nlayout: post\ntitle: \"HackSXB\"\n"
        f"date: '{now:%Y-%m-%d %H:%M:%S %z}'\n"
        f"event_date: '{ev_dt:%Y-%m-%d %H:%M:%S %z}'\n"
        f"event_info: {event_info(ev_dt)}\n"
        f"event_location: {location}\n"
        "source: strapi\n"
        + (f"event_registration: {json.dumps(registration)}\n" if registration else "")
        + "---\n\n\n"
    )
    body = blocks_to_markdown(ev.get("description"))
    return f"{ev['startDate']}-hacksxb-{ev['startDate']}.markdown", fm + (body + "\n" if body else BODY)


def sync(events, posts_dir, now, dry_run):
    known = existing_event_dates(posts_dir)
    hack = sorted(filter(is_hacksxb, events), key=lambda e: e["startDate"])
    print(f"{len(events)} événement(s) à venir, {len(hack)} HackSXB")
    for ev in hack:
        day = ev["startDate"]
        if day in known:
            if update_registration(posts_dir / known[day], pick_registration(ev), dry_run):
                print(f"inscription mise à jour {day} ({known[day]})")
            else:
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

    # description Strapi Blocks -> Markdown
    txt = lambda t, **kw: dict(type="text", text=t, **kw)
    para = lambda *c: {"type": "paragraph", "children": list(c)}
    blocks = [
        para(txt("Salut "), txt("gras", bold=True), txt(" et "), txt("italique ", italic=True),
             {"type": "link", "url": "https://a.fr/x_(y)", "children": [txt("lien")]}),
        para(txt("")),
        {"type": "heading", "level": 1, "children": [txt("Titre")]},
        {"type": "list", "format": "unordered", "children": [
            {"type": "list-item", "children": [txt("un")]}, {"type": "list-item", "children": [txt("deux")]}]},
        {"type": "list", "format": "ordered", "children": [{"type": "list-item", "children": [txt("a")]}]},
        {"type": "inconnu", "children": [txt("garde le texte")]},
    ]
    assert blocks_to_markdown(blocks) == (
        "Salut **gras** et *italique* [lien](https://a.fr/x_%28y%29)\n\n### Titre\n\n- un\n- deux\n\n"
        "1. a\n\ngarde le texte")
    assert blocks_to_markdown([para(txt("<script>alert(1)</script> & co"))]) == "&lt;script&gt;alert(1)&lt;/script&gt; &amp; co"
    assert blocks_to_markdown([para(txt("- pas une liste"))]) == "\\- pas une liste"
    assert blocks_to_markdown([{"type": "image", "image": {"url": "https://s3/a.jpg", "alternativeText": "x]{y}"}}]) == "![xy](https://s3/a.jpg)"
    assert blocks_to_markdown([{"type": "image", "image": {"url": "javascript:x"}}]) == ""
    inj = blocks_to_markdown([para(txt("{{ site.x }} {% raw %} x{: onclick=\"a\"}"))])
    assert "{" not in inj and "}" not in inj, inj
    js = para({"type": "link", "url": "javascript:alert(1)", "children": [txt("clic")]})
    assert blocks_to_markdown([js]) == "clic"
    for vide in (None, [], [para(txt(""))], [para(txt("  "))], "texte"):
        assert blocks_to_markdown(vide) == ""
        assert render(dict(new, description=vide), now)[1].endswith(BODY)
    rich = render(dict(new, description=[para(txt("Hello"))]), now)[1]
    assert rich.endswith("---\n\n\nHello\n") and "Rendez-vous sur" not in rich

    # event_registration : première URL http(s) de inscription
    ins = lambda *u: dict(new, inscription=[{"label": "x", "url": x} for x in u])
    assert 'event_registration: "https://d.com/e/1"\n' in render(ins("javascript:x", "https://d.com/e/1", "https://z.fr"), now)[1]
    assert "event_registration" not in render(ins("javascript:x", "mailto:a@b.fr"), now)[1]
    assert "event_registration" not in render(new, now)[1]
    assert pick_registration(ins("https://discord.com/e/1", "https://www.helloasso.com/a/b")) == "https://www.helloasso.com/a/b"
    # mise à jour du seul lien, et seulement sur un post source: strapi
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        name, text = render(ins("https://discord.com/e/1"), now)
        (d / name).write_text(text.replace("\n\n\n", "\n\n\nCORPS ÉDITÉ\n", 1))
        (d / "2027-02-26-main.markdown").write_text("---\nevent_date: '2027-02-26 19:00:00 +0100'\n---\nmain\n")
        hello = "https://www.helloasso.com/associations/alsace-digitale/evenements/x"
        sync([ins("https://discord.com/e/1", hello), dict(ins(hello), startDate="2027-02-26")], d, now, dry_run=False)
        t = (d / name).read_text()
        assert f'event_registration: "{hello}"' in t and "discord.com/e/1" not in t and "CORPS ÉDITÉ" in t, t
        assert "helloasso" not in (d / "2027-02-26-main.markdown").read_text()
        assert not update_registration(d / name, hello, False)  # déjà à jour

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
