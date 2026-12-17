#!/usr/bin/env python3
"""Build The Lou Sports Talk site from the podcast feed.

    python build.py            -> dist/     reads the live feed (this is what the scheduled deploy runs)
    python build.py --feed feed.xml  -> dist/  builds from a saved copy of the feed (no internet needed)
    python build.py --sample   -> preview/  uses tests/sample-feed.xml, for checking layout offline

Page layouts live in templates/. Names, links and team settings live in config.json.
Episodes are never typed in by hand: they come from the feed every time this runs.
"""
import html
import json
import re
import shutil
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
SAMPLE = '--sample' in sys.argv
OUT = ROOT / ('preview' if SAMPLE else 'dist')
ITUNES = '{http://www.itunes.com/dtds/podcast-1.0.dtd}'

CFG = json.loads((ROOT / 'config.json').read_text('utf-8'))
SITE = CFG['domain'].rstrip('/')
MIC = CFG.get('mic_drop', {})
NAME = CFG['site_name']
TEAMS = CFG['teams']
TEAM = {t['slug']: t for t in TEAMS}
LABELS = {'instagram': 'Instagram', 'youtube': 'YouTube', 'spotify': 'Spotify',
          'apple': 'Apple Podcasts', 'x': 'X', 'facebook': 'Facebook'}
esc = lambda s: html.escape(str(s), quote=True)
CREW_DIR = ROOT / 'static' / 'assets' / 'crew'
CREW_PHOTOS = {}  # filled in at build time: person's name -> photo path inside the site


# ---------------------------------------------------------------- templates
def fill(template, **kw):
    """Replace {{key}} placeholders in a template in a single pass."""
    s = (ROOT / 'templates' / template).read_text('utf-8')

    def sub(m):
        if m.group(1) not in kw:
            raise KeyError(f'{template}: no value for {{{{{m.group(1)}}}}}')
        return str(kw[m.group(1)])

    return re.sub(r'\{\{(\w+)\}\}', sub, s)


def write(path, text):
    p = OUT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, 'utf-8')


# --------------------------------------------------------------------- feed
def load_feed():
    if SAMPLE:
        return (ROOT / 'tests' / 'sample-feed.xml').read_bytes()
    if '--feed' in sys.argv:  # build from a saved copy of the feed instead of downloading it
        return Path(sys.argv[sys.argv.index('--feed') + 1]).read_bytes()
    cache = ROOT / 'data' / 'feed-cache.xml'
    try:
        req = Request(CFG['feed_url'], headers={'User-Agent': 'lou-sports-talk-site-builder'})
        with urlopen(req, timeout=30) as r:
            data = r.read()
        ET.fromstring(data)  # make sure it is real XML before trusting it
        cache.parent.mkdir(exist_ok=True)
        cache.write_bytes(data)
        return data
    except Exception as e:  # network or parse problem
        if cache.exists():
            print(f'WARNING: could not fetch the feed ({e}); using the last saved copy.')
            return cache.read_bytes()
        sys.exit(f'ERROR: could not fetch the feed ({e}) and there is no saved copy. Nothing was built.')


def slugify(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:70].rstrip('-')


def clean_paras(raw):
    s = re.sub(r'<br\s*/?>|</p>', '\n', raw or '')
    s = html.unescape(re.sub(r'<[^>]+>', '', s))
    paras = [re.sub(r'[ \t ]+', ' ', p).strip() for p in s.split('\n')]
    return [p for p in paras if p and not p.lower().startswith('learn more about your ad choices')]


def fmt_date(dt):
    return f'{dt.strftime("%b")} {dt.day}, {dt.year}'


def fmt_dur(raw):
    try:
        parts = [int(float(x)) for x in (raw or '').strip().split(':')]
    except ValueError:
        return ''
    if not parts:
        return ''
    secs = parts[0] if len(parts) == 1 else parts[0] * 60 + parts[1] if len(parts) == 2 else parts[0] * 3600 + parts[1] * 60 + parts[2]
    return f'{max(1, round(secs / 60))} min'


def guests_from(title):
    m = re.search(r'\bft\.?\s+(.+)$', title, re.I)
    if not m:
        return []
    return [g.strip() for g in re.split(r',|\s&\s|\sand\s', m.group(1)) if g.strip()]


def teams_for(title):
    t = title.lower()
    return [x['slug'] for x in TEAMS
            if any(re.search(r'\b' + re.escape(k.lower()) + r'\b', t) for k in x['keywords'])]


def parse_feed(data):
    ch = ET.fromstring(data).find('channel')
    img_el = ch.find(ITUNES + 'image')
    img = (img_el.get('href') if img_el is not None else '') or ''
    img = re.sub(r'max-w=\d+', 'max-w=800', re.sub(r'max-h=\d+', 'max-h=800', img))
    eps, used = [], set()
    for it in ch.findall('item'):
        if (it.findtext(ITUNES + 'episodeType') or '').strip().lower() == 'trailer':
            continue
        raw = (it.findtext('title') or '').strip()
        try:
            dt = parsedate_to_datetime(it.findtext('pubDate'))
        except Exception:
            continue
        if dt.tzinfo is None:  # "-0000" dates parse as naive; make every date comparable
            dt = dt.replace(tzinfo=timezone.utc)
        if not raw:
            continue
        m = re.match(r'^(?:episode|ep\.?)\s*(\d+)\s*[:\-–—]\s*(.+)$', raw, re.I)
        num = int(m.group(1)) if m else None
        if num is None and (it.findtext(ITUNES + 'episode') or '').strip().isdigit():
            num = int(it.findtext(ITUNES + 'episode').strip())
        title = m.group(2).strip() if m else raw
        enc = it.find('enclosure')
        slug = f'{num}-{slugify(title)}' if num else f'{dt.date().isoformat()}-{slugify(title)}'
        while slug in used:
            slug += '-x'
        used.add(slug)
        paras = clean_paras(it.findtext('description') or it.findtext(ITUNES + 'summary'))
        # The title decides the team. Only if the title names none do we fall back to the description.
        tm = teams_for(title) or teams_for(' '.join(paras))
        eps.append({
            'num': num, 'title': title, 'dt': dt, 'date': fmt_date(dt),
            'dur': fmt_dur(it.findtext(ITUNES + 'duration')),
            'paras': paras,
            'audio': (enc.get('url') if enc is not None else '') or '',
            'guests': guests_from(title), 'teams': tm, 'slug': slug,
        })
    eps.sort(key=lambda e: e['dt'], reverse=True)
    if not eps:
        sys.exit('ERROR: the feed had no episodes. Nothing was built.')
    return img, eps


# ------------------------------------------------------------------ helpers
def trunc(s, n):
    s = s.strip()
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0].rstrip('.,;:-') + '…'


def label(ep):
    return f'EP {ep["num"]}' if ep['num'] else 'EPISODE'


def eurl(ep, root):
    return f'{root}episode/{ep["slug"]}.html'


def primary(ep):
    return TEAM[ep['teams'][0]] if ep['teams'] else None


def ext(url, text):
    return f'<a href="{esc(url)}" target="_blank" rel="noopener">{esc(text)}</a>'


def socials():
    return ''.join(ext(CFG['links'][k], LABELS[k]) for k in LABELS if CFG['links'].get(k))


def listen_links():
    return ''.join(ext(CFG['links'][k], LABELS[k]) for k in ('spotify', 'apple', 'youtube') if CFG['links'].get(k))


def team_count(slug):
    n = len(BY_TEAM[slug])
    return f'{n} episode{"" if n == 1 else "s"}'


def nav(root, active):
    items = [('index.html', 'Home', 'home'), ('episodes.html', 'Episodes', 'episodes'),
             ('stl-sports.html', 'STL Sports', 'teams'), ('about.html', 'About', 'about')]
    if MIC.get('enabled') and MIC.get('embed'):
        items.append(('mic-drop.html', 'Mic Drop', 'mic'))
    items.append(('contact.html', 'Contact', 'contact'))
    links = ''.join(
        '<a href="%s%s"%s>%s</a>' % (root, h, ' aria-current="page"' if k == active else '', t)
        for h, t, k in items)
    logo = (f'<img src="{root}{esc(CFG["logo"])}" alt="" width="44" height="44">' if CFG['logo']
            else '<i>YOUR<br>LOGO</i>')
    return fill('partials/nav.html', root=root, logo=logo, site_name=esc(NAME), links=links,
                listen_url=eurl(EPS[0], root))


def page(path, title, desc, content, active='', root='', hero=False, og_type='website',
         ld=None, robots='index, follow, max-image-preview:large', canonical=None):
    n = nav(root, active)
    if hero:
        header = fill('partials/hero.html', nav=n, listen_url=eurl(EPS[0], root),
                      youtube=esc(CFG['links']['youtube']), socials=socials())
    else:
        header = f'<header class="sub"><div class="wrap">{n}</div></header>'
    partner = CFG['partner']
    partner_line = (f'Proud partner: <a href="{esc(partner["url"])}" rel="sponsored noopener">{esc(partner["name"])}</a>'
                    if partner else '')
    footer = fill('partials/footer.html', site_name=esc(NAME), tagline=esc(CFG['tagline']),
                  partner_line=partner_line, socials=socials(), email=esc(CFG['email']),
                  year=datetime.now().year)
    banner = ('<div class="banner">Preview with sample data. Real episodes load when the site builds from the live feed.</div>'
              if SAMPLE else '')
    canon = canonical or (SITE + '/' + ('' if path == 'index.html' else path))
    ld_json = json.dumps(ld or {}, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
    write(path, fill('base.html', title=esc(title), description=esc(desc), canonical=esc(canon), robots=robots,
                     root=root, og_type=og_type, site_name=esc(NAME), og_image=SITE + '/assets/og-image.png',
                     jsonld=ld_json, banner=banner, header=header, content=content, footer=footer))


def crumbs_ld(trail):
    return {'@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': i + 1, 'name': n, 'item': u} for i, (n, u) in enumerate(trail)]}


# --------------------------------------------------------------- components
def ep_feature(ep, root):
    art = (f'<img class="cover" src="{esc(SHOW_IMG)}" alt="{esc(NAME)} cover art" width="400" height="400" loading="lazy">'
           if SHOW_IMG else f'<div>{label(ep)}</div>')
    audio = f'<audio controls preload="none" src="{esc(ep["audio"])}"></audio>' if ep['audio'] else ''
    return fill('partials/feature.html', art=art, label=label(ep), date=esc(ep['date'].upper()),
                url=eurl(ep, root), title=esc(ep['title']),
                summary=esc(trunc(ep['paras'][0], 220)) if ep['paras'] else '',
                audio=audio, dur=esc(ep['dur']))


def ep_mini(ep, root, prefix=''):
    return fill('partials/mini.html', url=eurl(ep, root), label=prefix + label(ep), date=esc(ep['date']),
                title=esc(ep['title']))


def ep_row(ep, root):
    t = primary(ep)
    blob = ' '.join([ep['title'], ' '.join(ep['guests']), ' '.join(TEAM[s]['short'] for s in ep['teams']),
                     ep['paras'][0] if ep['paras'] else '']).lower()
    return fill('partials/row.html', url=eurl(ep, root), teams=' '.join(ep['teams']), search=esc(blob),
                label=label(ep), title=esc(ep['title']), date=esc(ep['date']),
                dur=esc(f' · {ep["dur"]}') if ep['dur'] else '',
                tag=f'<span class="tag">{esc(t["short"])}</span>' if t else '')


def team_card(t, root):
    return fill('partials/team_card.html', root=root, css=t['css'], slug=t['slug'], emoji=t['emoji'],
                name=esc(t['name']), card=esc(t['card']), count=team_count(t['slug']))


def partner_block():
    p = CFG['partner']
    logo = (f'<img class="lg" src="{esc(p["logo"])}" alt="{esc(p["name"])} logo" width="90" height="90">' if p.get('logo')
            else f'<div class="lg">{esc(p["name"])} logo</div>')
    return fill('partials/partner.html', logo=logo, name=esc(p['name']), blurb=esc(p['blurb']),
                url=esc(p['url']), button=esc(p['button']))


def stats_block():
    top = max(TEAMS, key=lambda t: len(BY_TEAM[t['slug']]))
    return fill('partials/stats.html', episodes=len(EPS), since=EPS[-1]['dt'].year,
                top_count=len(BY_TEAM[top['slug']]), top_name=esc(top['short']))


def recent_guests(eps, limit):
    seen = []
    for e in eps:
        for g in e['guests']:
            if g not in seen:
                seen.append(g)
    return seen[:limit]


def guest_list(names):
    return '<ul class="gchips">' + ''.join(f'<li>{esc(n)}</li>' for n in names) + '</ul>'


# -------------------------------------------------------------------- pages
def build_index():
    page('index.html', f'{NAME} | St. Louis Sports Podcast',
         'St. Louis sports talk, opinions and reactions. Cardinals, Blues, Mizzou football and the NFL, from fans who live and breathe STL sports.',
         fill('pages/index.html', feature=ep_feature(EPS[0], ''), minis=''.join(ep_mini(e, '') for e in EPS[1:4]),
              stats=stats_block(), team_cards=''.join(team_card(t, '') for t in TEAMS),
              crew_cards=''.join(crew_card(c) for c in visible_crew()), partner=partner_block()),
         active='home', hero=True,
         ld={'@context': 'https://schema.org', '@graph': [
             {'@type': 'WebSite', 'name': NAME, 'url': SITE + '/'},
             {'@type': 'PodcastSeries', 'name': NAME, 'url': SITE + '/',
              'description': 'St. Louis sports talk, opinions and reactions.',
              'sameAs': [v for v in CFG['links'].values() if v]}]})


def build_episodes():
    chips = ''.join(f'<button type="button" aria-pressed="false" data-team="{t["slug"]}">{esc(t["short"])}</button>' for t in TEAMS)
    shorts = [t['short'] for t in TEAMS]
    phrase = ', '.join(shorts[:-1]) + ' and ' + shorts[-1]
    page('episodes.html', f'All Episodes | {NAME}',
         f'Browse all {len(EPS)} episodes of {NAME}, a St. Louis sports podcast covering the {phrase}. Search by guest or topic.',
         fill('pages/episodes.html', count=len(EPS), site_name=esc(NAME), chips=chips,
              rows='\n'.join(ep_row(e, '') for e in EPS), listen_links=listen_links()),
         active='episodes',
         ld={'@context': 'https://schema.org', **crumbs_ld([('Home', SITE + '/'), ('Episodes', SITE + '/episodes.html')])})


def build_team(t):
    eps = BY_TEAM[t['slug']]
    root = ''
    stats = f'<span>{team_count(t["slug"])}</span>' + (f'<span>Latest: {esc(eps[0]["date"])}</span>' if eps else '')
    if eps:
        feature = ep_feature(eps[0], root)
        rest = eps[1:13]
        more = ''
        if rest:
            more = ('<section class="band"><div class="wrap"><div class="head">'
                    f'<h2>More {esc(t["short"])} episodes</h2><a href="episodes.html?team={t["slug"]}">See all {len(eps)}</a></div>'
                    + '<div>' + ''.join(ep_row(e, root) for e in rest) + '</div></div></section>')
        names = recent_guests(eps, 10)
        guests = (f'<section><div class="wrap"><div class="head"><h2>Recent guests</h2></div>{guest_list(names)}</div></section>'
                  if names else '')
    else:
        feature, more, guests = '<p class="empty">No episodes on this topic yet. Check back soon.</p>', '', ''
    page(f'{t["slug"]}.html', f'{t["name"]} Podcast Episodes | {NAME}', trunc(t['blurb'], 155),
         fill('pages/team.html', css=t['css'], emoji=t['emoji'], name=esc(t['name']), short=esc(t['short']),
              blurb=esc(t['blurb']), stats=stats, feature=feature, more_section=more, guests_section=guests,
              other_cards=''.join(team_card(o, root) for o in TEAMS if o is not t)),
         active='teams',
         ld={'@context': 'https://schema.org', **crumbs_ld([('Home', SITE + '/'), ('STL Sports', SITE + '/stl-sports.html'),
                                                            (t['name'], f'{SITE}/{t["slug"]}.html')])})


def build_teams_hub():
    blocks = []
    for t in TEAMS:
        eps = BY_TEAM[t['slug']]
        latest = ''
        if eps:
            latest = (f'<small>Latest &middot; {esc(eps[0]["date"])}</small>'
                      f'<h3><a href="{eurl(eps[0], "")}">{esc(eps[0]["title"])}</a></h3>')
        names = recent_guests(eps, 4)
        guests = f'<p class="mutelabel">Recent guests</p>{guest_list(names)}<br>' if names else ''
        blocks.append(fill('partials/team_block.html', root='', css=t['css'], emoji=t['emoji'], name=esc(t['name']),
                           count=team_count(t['slug']), latest=latest, guests=guests, slug=t['slug'], short=esc(t['short'])))
    shorts = [t['short'] for t in TEAMS]
    phrase = ', '.join(shorts[:-1]) + ' & ' + shorts[-1]
    page('stl-sports.html', f'{phrase} Talk | {NAME}',
         f'The teams we talk about most on {NAME}: {", ".join(shorts[:-1])} and {shorts[-1]}. Browse episodes and guests by team.',
         fill('pages/teams.html', blocks='\n'.join(blocks)), active='teams',
         ld={'@context': 'https://schema.org', **crumbs_ld([('Home', SITE + '/'), ('STL Sports', SITE + '/stl-sports.html')])})


def build_episode(i, ep):
    root = '../'
    team = primary(ep)
    same = [e for e in EPS if e is not ep and team and team['slug'] in e['teams']]
    related = (same or [e for e in EPS if e is not ep])[:3]
    older = EPS[i + 1] if i + 1 < len(EPS) else None
    newer = EPS[i - 1] if i > 0 else None
    paras = '\n'.join(f'<p>{esc(p)}</p>' for p in ep['paras']) or '<p>Press play to hear this one.</p>'
    audio = f'<audio controls preload="none" src="{esc(ep["audio"])}"></audio>' if ep['audio'] else ''
    tags = ''.join(f'<a class="tag" href="../{s}.html">{esc(TEAM[s]["short"])}</a>' for s in ep['teams'])
    guests = f'<h2>Featuring</h2>{guest_list(ep["guests"])}' if ep['guests'] else ''
    desc = trunc(ep['paras'][0], 155) if ep['paras'] else f'{label(ep)} of {NAME}: {ep["title"]}.'
    url = f'{SITE}/episode/{ep["slug"]}.html'
    node = {'@type': 'PodcastEpisode', 'name': ep['title'], 'url': url, 'datePublished': ep['dt'].date().isoformat(),
            'description': desc, 'partOfSeries': {'@type': 'PodcastSeries', 'name': NAME, 'url': SITE + '/'}}
    if ep['num']:
        node['episodeNumber'] = ep['num']
    if ep['audio']:
        node['associatedMedia'] = {'@type': 'MediaObject', 'contentUrl': ep['audio']}
    # Two episodes can share a title; add the number so every page title stays unique for Google.
    same_title = sum(1 for e in EPS if e['title'] == ep['title']) > 1
    page_title = f'{ep["title"]} ({label(ep).title()}) | {NAME}' if same_title else f'{ep["title"]} | {NAME}'
    page(f'episode/{ep["slug"]}.html', page_title, desc,
         fill('pages/episode.html', label=label(ep), date=esc(ep['date'].upper()),
              dur_board=f'<b>{esc(ep["dur"].upper())}</b>' if ep['dur'] else '', title=esc(ep['title']),
              tags=tags, audio=audio, listen_links=listen_links(), paras=paras, guests=guests,
              rel_label=f'{esc(team["short"])} episodes' if same else 'episodes',
              related=''.join(ep_mini(e, root) for e in related),
              prev=(ep_mini(older, root, '← Older · ').replace('class="mini"', 'class="mini prev"') if older else ''),
              next=(ep_mini(newer, root, 'Newer · ').replace('class="mini"', 'class="mini next"') if newer else '')),
         active='episodes', root=root, og_type='article', canonical=url,
         ld={'@context': 'https://schema.org', '@graph': [node, crumbs_ld([
             ('Home', SITE + '/'), ('Episodes', SITE + '/episodes.html'), (ep['title'], url)])]})


def publish_crew_photos():
    """Find each person's photo in static/assets/crew/ by filename (first-last.jpg) and copy it into the site.
    Big phone photos are shrunk when Pillow is installed."""
    found = {}
    print('Crew photos (looking in %s):' % CREW_DIR.relative_to(ROOT))
    if not CREW_DIR.exists():
        print('  That folder does not exist, so no photos were added.')
        return found
    try:
        from PIL import Image, ImageOps
    except ImportError:
        Image = None
    everything = [p for p in CREW_DIR.iterdir()
                  if p.is_file() and p.name.lower() != 'readme.txt' and not p.name.startswith('.')]
    files = [p for p in everything if p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp')]
    used = set()
    for c in CFG['crew']:
        key = slugify(c['name'])
        mine = []
        for p in files:
            m = re.fullmatch(re.escape(key) + r'(?:-(\d+))?', p.stem.lower())
            if m:
                mine.append((int(m.group(1) or 0), p.name, p))
        if not mine:
            hidden = ' (hidden on the site)' if c.get('hidden') else ''
            print('  %-18s NOT FOUND: no file named %s.jpg / .jpeg / .png / .webp%s' % (c['name'], key, hidden))
            continue
        mine.sort(key=lambda t: t[:2])  # ethan-hannaford.jpg first, then -2, -3, ...
        out = OUT / 'assets' / 'crew'
        out.mkdir(parents=True, exist_ok=True)
        paths, names = [], []
        for _, _, src in mine:
            stem = key if not paths else f'{key}-{len(paths) + 1}'
            try:
                if Image:
                    dest = out / (stem + '.jpg')
                    im = ImageOps.exif_transpose(Image.open(src)).convert('RGB')
                    im.thumbnail((900, 900))
                    im.save(dest, 'JPEG', quality=85, optimize=True)
                else:
                    dest = out / (stem + src.suffix.lower())
                    shutil.copyfile(src, dest)
            except Exception as e:
                print('  %-18s could not read %s (%s); skipped' % (c['name'], src.name, e))
                continue
            used.add(src.name)
            names.append(src.name)
            paths.append('assets/crew/' + dest.name)
        if paths:
            found[c['name']] = paths  # first = main photo, the rest = extras
            print('  %-18s found %d photo(s): %s' % (c['name'], len(paths), ', '.join(names)))
    ignored = sorted(p.name for p in everything if p.name not in used)
    if ignored:
        print('  IGNORED (name or file type does not match any crew member): ' + ', '.join(ignored))
    return found


def visible_crew():
    return [c for c in CFG['crew'] if not c.get('hidden')]


def crew_img(c):
    p = (CREW_PHOTOS.get(c['name']) or [None])[0]
    return (f'<img class="ph" src="{esc(p)}" alt="{esc(c["name"])}" width="400" height="400" loading="lazy">' if p
            else '<div class="ph">Photo coming soon</div>')


def crew_thumbs(c):
    extra = (CREW_PHOTOS.get(c['name']) or [])[1:]
    if not extra:
        return ''
    return '<div class="thumbs">' + ''.join(
        f'<a href="{esc(p)}" target="_blank" rel="noopener"><img src="{esc(p)}" alt="{esc(c["name"])}, photo {i}" '
        f'width="96" height="96" loading="lazy"></a>' for i, p in enumerate(extra, start=2)) + '</div>'


def crew_card(c):
    role = f'<p>{esc(c["role"])}</p>' if c.get('role') else ''
    return f'<div>{crew_img(c)}<h3>{esc(c["name"])}</h3>{role}</div>'


def crew_member(c):
    role = f'<p class="role">{esc(c["role"])}</p>' if c.get('role') else ''
    bio = ''.join(f'<li>{esc(b)}</li>' for b in c.get('bio', []))
    return (f'<article class="member">{crew_img(c)}<div><h3>{esc(c["name"])}</h3>{role}'
            f'{"<ul>" + bio + "</ul>" if bio else ""}{crew_thumbs(c)}</div></article>')


def build_about():
    story = '\n'.join(f'<p>{esc(p)}</p>' for p in CFG['about_story'])
    crew = '<div class="members">' + ''.join(crew_member(c) for c in visible_crew()) + '</div>'
    people = []
    for c in visible_crew():
        person = {'@type': 'Person', 'name': c['name']}
        if c.get('role'):
            person['jobTitle'] = c['role']
        if CREW_PHOTOS.get(c['name']):
            person['image'] = f'{SITE}/{CREW_PHOTOS[c["name"]][0]}'
        people.append(person)
    page('about.html', f'About {NAME} | St. Louis Sports Podcast',
         f'Meet the crew behind {NAME}, a St. Louis sports podcast built by fans who live and breathe STL sports.',
         fill('pages/about.html', story=story, crew=crew, stats=stats_block(), listen_links=listen_links(),
              partner=partner_block()),
         active='about',
         ld={'@context': 'https://schema.org',
             '@graph': [crumbs_ld([('Home', SITE + '/'), ('About', SITE + '/about.html')])] + people})


def build_contact():
    q = lambda s: quote(f'{s}')
    page('contact.html', f'Contact & Sponsorships | {NAME}',
         f'Get in touch with {NAME} for questions, guest ideas and sponsorship inquiries.',
         fill('pages/contact.html', email=esc(CFG['email']), subj_hello=q(f'Hello from the {NAME} site'),
              subj_guest=q('Guest idea'), subj_sponsor=q('Sponsorship inquiry'), all_links=socials()),
         active='contact',
         ld={'@context': 'https://schema.org', **crumbs_ld([('Home', SITE + '/'), ('Contact', SITE + '/contact.html')])})


def build_mic_drop():
    if not (MIC.get('enabled') and MIC.get('embed')):
        return
    page('mic-drop.html', f'Mic Drop: Send Us Your Take | {NAME}',
         f'Record a 30-second voice memo with your St. Louis sports take for {NAME}. The best ones get played on the show.',
         fill('pages/mic-drop.html', embed=MIC['embed'], email=esc(CFG['email']),
              subj=quote('Mic Drop clip'), instagram=esc(CFG['links']['instagram'])),
         active='mic',
         ld={'@context': 'https://schema.org', **crumbs_ld([('Home', SITE + '/'), ('Mic Drop', SITE + '/mic-drop.html')])})


def build_404():
    write('404.html', fill('base.html', title=esc(f'Page not found | {NAME}'), description='Page not found.',
                           canonical=esc(SITE + '/404.html'), robots='noindex', root='/', og_type='website',
                           site_name=esc(NAME), og_image=SITE + '/assets/og-image.png', jsonld='{}', banner='',
                           header=f'<header class="sub"><div class="wrap">{nav("/", "")}</div></header>',
                           content=fill('pages/404.html', root='/'),
                           footer=fill('partials/footer.html', site_name=esc(NAME), tagline=esc(CFG['tagline']),
                                       partner_line='', socials=socials(), email=esc(CFG['email']),
                                       year=datetime.now().year)))


def build_seo_files():
    today = datetime.now().date().isoformat()
    latest = EPS[0]['dt'].date().isoformat()
    urls = [('', latest), ('episodes.html', latest), ('stl-sports.html', latest), ('about.html', today),
            ('contact.html', today)]
    if MIC.get('enabled') and MIC.get('embed'):
        urls.append(('mic-drop.html', today))
    urls += [(f'{t["slug"]}.html', BY_TEAM[t['slug']][0]['dt'].date().isoformat() if BY_TEAM[t['slug']] else today)
             for t in TEAMS]
    urls += [(f'episode/{e["slug"]}.html', e['dt'].date().isoformat()) for e in EPS]
    body = ''.join(f'  <url><loc>{SITE}/{p}</loc><lastmod>{d}</lastmod></url>\n' for p, d in urls)
    write('sitemap.xml', f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}</urlset>\n')
    write('robots.txt', f'User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n')


# --------------------------------------------------------------------- main
SHOW_IMG, EPS = parse_feed(load_feed())  # fetch first: if this fails, nothing below runs
if OUT.exists():
    shutil.rmtree(OUT)
shutil.copytree(ROOT / 'static', OUT, ignore=shutil.ignore_patterns('crew'))
CREW_PHOTOS = publish_crew_photos()
BY_TEAM = {t['slug']: [e for e in EPS if t['slug'] in e['teams']] for t in TEAMS}

build_index()
build_episodes()
build_teams_hub()
for t in TEAMS:
    build_team(t)
for i, e in enumerate(EPS):
    build_episode(i, e)
build_about()
build_contact()
build_mic_drop()
build_404()
build_seo_files()

untagged = sum(1 for e in EPS if not e['teams'])
counts = ', '.join('%s %d' % (t['short'], len(BY_TEAM[t['slug']])) for t in TEAMS)
print('Built %d episodes into %s/ (%s; %d with no team in the title)' % (len(EPS), OUT.name, counts, untagged))
