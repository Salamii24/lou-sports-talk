# How this site works

The pages are **generated** from the podcast feed. When a new episode is published, a rebuild creates its
page, updates the team pages and archive, and refreshes the sitemap. Nobody types episodes in.

## Editing: where to change things

| I want to change... | Edit this file |
|---|---|
| Names, links, email, crew, partner link, About text, team descriptions, website address | `config.json` |
| The layout or wording of one page (home, about, contact, ...) | the matching file in `templates/pages/` |
| Colors, fonts, spacing | `static/css/styles.css` |
| Logo, photos, share image | put the file in `static/assets/`, then point to it in `config.json` |

The files in `templates/pages/` are ordinary HTML. The `{{like_this}}` pieces are filled in by the builder; leave them as they are.

**Do not edit the finished pages** (`index.html`, `episodes.html`, `episode/...`). They are rewritten on every rebuild,
so changes made there disappear. Change the source files above instead.

## Things still to fill in

1. `domain` in `config.json`: replace `https://www.YOURDOMAIN.com` with the real address before launch.
2. Host photos (see "Adding host photos" below). Until they are added the site shows "Photo coming soon" boxes.
3. Optionally, review the team `blurb`/`card` text in `config.json`.

The show logo, browser icon and link-preview image were made from the show's artwork, and the YouPlaySports logo and link are
set in `config.json` under `partner`. To swap a logo, replace the file in `static/assets/` (`logo.png`, `youplaysports.png`,
`og-image.png`, `favicon.png`, `apple-touch-icon.png`).

## Adding host photos

Put each photo in **`static/assets/crew/`** and name it after the person, lowercase, first-last:

```
ethan-hannaford.jpg    daniel-hinkamp.jpg    dylan-hampel.jpg    joshua-barclay.jpg    adam-akbani.jpg
```

- More than one photo of a person: add `-2`, `-3`, `-4` (`ethan-hannaford-2.jpg`, ...). The plain name is the main photo
  (shown big and on the home page); the extras appear as small thumbnails on the About page.
- `.jpg`, `.jpeg`, `.png` and `.webp` all work. Nothing in `config.json` needs editing: the site finds photos by name.
- For the main photo pick one with the face in the upper half; it is shown as a square. Big phone photos are fine, the build shrinks them.
- Photos appear after the next rebuild (on GitHub that happens automatically a few minutes after saving the file).

## Crew, story and partner text

All in `config.json`: `about_story` (paragraphs on the About page), `crew` (name, role, bullet-list `bio`; add or remove people freely,
or add `"hidden": true` to a person to hide them), and `partner` (name, blurb, button text, link, logo).

## How episodes are sorted into teams

The team name in the **episode title** decides (for example "Cardinals Season Recap" goes to Cardinals). If the title
names no team, the episode description is checked instead. An episode that mentions two teams appears on both team pages.
Keywords for each team are in `config.json`. Episodes that match nothing still appear in the archive.

## Building on your own computer (optional)

Needs Python 3.8+ and nothing else.

```
python build.py                   # downloads the live feed, writes dist/
python build.py --feed feed.xml   # builds from a saved copy of the feed
python build.py --sample          # fake data, writes preview/
```

## Putting it online with automatic updates (free): GitHub Pages

1. Create a GitHub repository and upload the contents of this folder (including the hidden `.github` folder).
2. Repo **Settings > Pages > Build and deployment > Source: GitHub Actions**.
3. `.github/workflows/deploy.yml` then rebuilds and publishes the site on every change and **every 6 hours**.
   To publish immediately: **Actions > Build and deploy site > Run workflow**.
4. Custom domain: Settings > Pages > Custom domain (buy the domain in Ethan's name), then set `domain` in `config.json`.

To change something later: edit the file on GitHub (pencil icon) and save. The site updates within a couple of minutes.

Notes:
- If the feed can't be reached during a build, the build stops and the last good site stays online.
- GitHub pauses scheduled runs after about 60 days with no activity in the repo. If new episodes stop appearing,
  open the Actions tab and re-enable the workflow, or make any small edit.
- Netlify and Cloudflare Pages also work: build command `python build.py`, publish folder `dist`, plus a scheduled build.
