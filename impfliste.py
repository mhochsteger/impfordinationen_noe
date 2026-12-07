from concurrent.futures import ThreadPoolExecutor
import argparse, html, json, re, sqlite3, subprocess, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

BASE = "https://www.arztnoe.at"
PAGE = BASE + "/impfpraxis-noe"
UA = "impfliste-noe/1.0"
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
DPI = 100


def get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", "replace")


def pdf_words(pdf):
    out = subprocess.run(["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    pages = []
    for page in out.split("<page ")[1:]:
        pages.append([(float(a), float(b), float(c), float(d), html.unescape(w)) for a, b, c, d, w in
                      re.findall(r'xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)<', page)])
    return pages


def render(pdf, page, tmp):
    base = Path(tmp) / "p"
    subprocess.run(["pdftoppm", "-r", str(DPI), "-f", str(page), "-l", str(page), str(pdf), str(base)], check=True)
    f = next(Path(tmp).glob("p*.ppm"))
    data = f.read_bytes()
    f.unlink()
    m = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
    w, h = int(m[1]), int(m[2])
    return w, h, data[m.end():]


class Img:
    def __init__(self, w, h, px):
        self.w, self.h, self.px = w, h, px

    def rgb(self, x, y):
        i = 3 * (y * self.w + x)
        return self.px[i], self.px[i + 1], self.px[i + 2]

    def dark(self, x, y):
        c = self.rgb(x, y)
        return max(c) < 160 and max(c) - min(c) < 40


def lines_of(words):
    rows = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if rows and abs(rows[-1][0] - w[1]) < 3:
            rows[-1][1].append(w)
        else:
            rows.append([w[1], [w]])
    return [(y, " ".join(x[4] for x in sorted(ws))) for y, ws in rows]


def parse_pdf(pdf):
    pages = pdf_words(pdf)
    first = lines_of(pages[0])
    hy = next(w[3] for w in pages[0] if w[4] == "Detailinfos")
    vaccines = [re.sub(r"^\d+\.\s*", "", t) for y, t in first if y < hy - 30 and re.match(r"\d+\.\s", t)]
    nv = len(vaccines)
    rows, bezirk = [], None
    with tempfile.TemporaryDirectory() as tmp:
        for pno, words in enumerate(pages, 1):
            img = Img(*render(pdf, pno, tmp))
            s = DPI / 72
            head = next((w for w in words if w[4] == "Titel"), None)
            if not head:
                continue
            vx = [(w[0] + w[2]) / 2 * s for w in words if abs(w[1] - head[1]) < 3 and w[4] in map(str, range(1, nv + 1))]
            top = int(head[3] * s)
            frac = [sum(img.dark(x, y) for y in range(top, img.h, 4)) for x in range(img.w)]
            xs = [x for x in range(int(max(vx)) + 5, img.w) if frac[x] > 0.7 * max(frac)]
            cols = [x / s for i, x in enumerate(xs) if i == 0 or x - xs[i - 1] > 3]
            if len(cols) != 9 or len(vx) != nv:
                raise RuntimeError(f"{pdf} page {pno}: found {len(cols)} column lines, {len(vx)} vaccine columns")
            x0, x1 = int(cols[3] * s) + 3, int(cols[4] * s) - 3
            ys = [y for y in range(top, img.h) if sum(img.dark(x, y) for x in range(x0, x1)) > 0.8 * (x1 - x0)]
            hl = [y / s for i, y in enumerate(ys) if i == 0 or y - ys[i - 1] > 2]

            def col(w):
                c = (w[0] + w[2]) / 2
                return next((i for i in range(8) if cols[i] <= c < cols[i + 1]), None)

            for ya, yb in zip(hl, hl[1:]):
                cell = [w for w in words if ya < (w[1] + w[3]) / 2 < yb]
                by = {i: [w for w in cell if col(w) == i] for i in range(8)}
                if not by[3]:
                    if cell:
                        bezirk = " ".join(t for y, t in lines_of(cell))
                    continue
                txt = lambda i: " ".join(t for y, t in lines_of(by[i]))
                names = lines_of(by[0] + by[1] + by[2])
                links = [(w[1], w[4]) for w in by[7] if "arztsuche" in w[4]]
                ym = int((ya + yb) / 2 * s)
                vac = [min(img.rgb(int(x), ym)) < 200 for x in vx]
                if len(links) <= 1:
                    team = []
                    name = " ".join(t for y, t in names)
                else:
                    name = " ".join(t for y, t in names if all(abs(y - ly) > 3 for ly, l in links))
                    team = [{"name": t, "link": l} for y, t in names for ly, l in links if abs(y - ly) < 3]
                rows.append({"bezirk": bezirk, "name": name, "ort": txt(3), "fach": txt(4),
                             "oegk": "X" in txt(5).upper(), "fremd": "X" in txt(6).upper(),
                             "link": links[0][1] if len(links) == 1 else None, "team": team,
                             "vaccines": [v for v, on in zip(vaccines, vac) if on]})
    return vaccines, rows


def text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def parse_detail(page):
    tiles = []
    for t in page.split('<div class="arztsuche-details__tile">')[1:]:
        m = re.search(r'<h3 class="arztsuche-details__header" data-id="\d+">(.*?)</h3>', t, re.S)
        if not m:
            continue
        p = re.search(r'<p class="arztsuche-details__paragraph">(.*?)</p>', t, re.S)
        addr = [text(x) for x in re.split(r"<br\s*/?>", p[1]) if text(x) and "Routenplaner" not in text(x)] if p else []
        web = re.search(r'body__icon--globe.*?href="([^"]+)"', t, re.S) or re.search(r'body__icon--globe.*?href="([^"]+)"', page[:page.find("data-id=")], re.S)
        hours = []
        for sec in re.split(r'<h4 class="arztsuche-details__header', t)[1:]:
            fach = text(sec[sec.index(">") + 1:sec.index("</h4>")])
            days = {}
            for item in re.findall(r'<li class="arztsuche-ordinationszeiten__item[^"]*">(.*?)</li>', sec, re.S):
                day = text(re.search(r'__day">(.*?)<', item)[1])
                times = [text(x) for x in re.findall(r'__opening-hours[^"]*">(.*?)<', item)]
                if "__tel-vereinbarung" in item:
                    times.append("nach tel. Vereinbarung")
                if day in DAYS:
                    days[day[:2]] = times
            note = ""
            if not days:
                n = re.search(r'Öffnungszeiten:</div>\s*<p[^>]*>(.*?)</p>', sec, re.S)
                note = text(n[1]) if n else ""
            hours.append({"fach": fach, "days": days, "note": note})
        tiles.append({"title": text(m[1]), "addr": addr,
                      "phone": text(re.search(r'href="tel:[^"]*"[^>]*>(.*?)</a>', t)[1]) if "tel:" in t else "",
                      "web": web[1] if web else "", "hours": hours})
    return tiles


def norm(s):
    return re.sub(r"[^a-z0-9äöüß]", "", s.lower())


def pick_tile(tiles, row):
    for ok in (lambda t: norm(row["name"]) == norm(t["title"]),
               lambda t: t["addr"] and norm(row["ort"]) in norm(t["addr"][-1]),
               lambda t: True):
        for t in tiles:
            if ok(t):
                return t


def did(link):
    return int(link.rstrip("/").split("/")[-1])


def fetch_details(db, links, max_age):
    have = {i: t for i, t in db.execute("SELECT id, fetched FROM doctors")}
    todo = sorted({did(l) for l in links if time.time() - have.get(did(l), 0) > max_age * 86400})
    print(len(todo), "Detailseiten laden")
    with ThreadPoolExecutor(4) as ex:
        for i, page in zip(todo, ex.map(lambda i: get(f"{BASE}/arztsuche/{i}"), todo)):
            db.execute("REPLACE INTO doctors VALUES (?,?,?)", (i, page, time.time()))
    db.commit()


def detail(db, link):
    r = db.execute("SELECT html FROM doctors WHERE id=?", (did(link),)).fetchone()
    return parse_detail(r[0]) if r else []


def geocode(db, addr, offline=False):
    plz = next((a for a in reversed(addr) if re.match(r"\d{4} ", a)), None)
    if not plz:
        return None
    street = addr[addr.index(plz) - 1] if addr.index(plz) > 0 else ""
    key = f"{street}, {plz}"
    r = db.execute("SELECT lat, lon FROM geo WHERE address=?", (key,)).fetchone()
    if r:
        return r if r[0] is not None else None
    if offline:
        return None
    res = None
    for q in ({"street": street, "postalcode": plz[:4], "city": plz[5:]}, {"postalcode": plz[:4], "city": plz[5:]}):
        print("geocode", q)
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({**q, "country": "Austria", "format": "json", "limit": 1})
        found = json.loads(get(url))
        time.sleep(1.1)
        if found:
            res = float(found[0]["lat"]), float(found[0]["lon"])
            break
    db.execute("REPLACE INTO geo VALUES (?,?,?)", (key, *(res or (None, None))))
    db.commit()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="aerzte.sqlite")
    ap.add_argument("--out", default="site")
    ap.add_argument("--max-age", type=float, default=30, help="Detailseiten nach so vielen Tagen neu laden")
    ap.add_argument("--offline", action="store_true", help="nur Daten aus der Datenbank verwenden")
    args = ap.parse_args()

    db = sqlite3.connect(args.db)
    db.execute("CREATE TABLE IF NOT EXISTS doctors (id INTEGER PRIMARY KEY, html TEXT, fetched REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS geo (address TEXT PRIMARY KEY, lat REAL, lon REAL)")

    pdfs = [urllib.parse.urljoin(BASE, html.unescape(u)) for u in dict.fromkeys(re.findall(r'href="([^"]+\.pdf)"', get(PAGE)))]
    vaccines, entries = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for i, url in enumerate(pdfs):
            f = Path(tmp) / f"{i}.pdf"
            f.write_bytes(get(url, binary=True))
            vs, rows = parse_pdf(f)
            print(url, len(rows), "Zeilen")
            off = len(vaccines)
            vaccines += vs
            for r in rows:
                links = [r["link"]] if r["link"] else [t["link"] for t in r["team"]]
                e = entries.setdefault((tuple(links), r["ort"], r["name"]), {**r, "v": []})
                e["v"] += [off + vs.index(v) for v in r["vaccines"]]
                e["oegk"] |= r["oegk"]
                e["fremd"] |= r["fremd"]

    if not args.offline:
        fetch_details(db, [k[0][0] for k in entries if k[0]], args.max_age)
    out = []
    for (links, _, _), e in entries.items():
        tile = pick_tile(detail(db, links[0]), e) if links else None
        tile = tile or {"addr": [], "phone": "", "web": "", "hours": []}
        ll = geocode(db, tile["addr"], args.offline)
        out.append({k: e[k] for k in ("name", "bezirk", "ort", "fach", "oegk", "fremd", "link", "team", "v")} |
                   {k: tile[k] for k in ("addr", "phone", "web", "hours")} | {"lat": ll and ll[0], "lon": ll and ll[1]})

    short = [re.split(r":? für |: ", re.sub(r"^Grippe / Influenza:\s*", "Grippe ", v))[0] for v in vaccines]
    data = {"updated": time.strftime("%Y-%m-%d"), "source": PAGE, "pdfs": pdfs,
            "vaccines": [{"short": s, "full": v} for s, v in zip(short, vaccines)], "entries": out}
    Path(args.out).mkdir(exist_ok=True)
    (Path(args.out) / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print(len(out), "Ordinationen,", sum(e["lat"] is None for e in out), "ohne Koordinaten")


if __name__ == "__main__":
    main()
