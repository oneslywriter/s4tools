# Deploying s4tools to a web host

Every push to `main` uploads the site to a web host over FTPS: [.github/workflows/deploy.yml](../.github/workflows/deploy.yml). It sends only what the site needs:
- `index.html`, `css/` and `js/`;
- `plugins/`, the plugin pack the Plugins view installs (its `pack.json` and each plugin's folder);
- `docs/guide.html`, `docs/GUIDE.md`, `docs/ghost-clips.html` and `docs/privacy.html`, the privacy notice;
- `docs/img/card.png`, the picture a shared link shows (see [The link picture](#the-link-picture));
- `LICENSE`;
- [htaccess](htaccess), uploaded as `.htaccess` (for Apache-style hosts);
- `version.json`, the commit, which it also writes into `index.html`. It goes up last; a page left open checks it every few minutes and asks for a reload when the site has a newer version.

The `.htaccess` makes the site https only (Web MIDI needs it) and makes browsers pick up new versions straight away.

The upload mirrors the folder: files the site no longer has are removed. Files a host keeps in a site's folder are left alone: `.well-known`, `cgi-bin` and `.ftpquota`.

Before uploading, the workflow lists the target folder, and stops if anything there would be deleted. That's anything other than the site's own files and those host files (`.well-known`, `cgi-bin`, `.ftpquota`, `error_log`). The error names what it found. So a wrong setting can't empty your home folder, a website's root or another site, and a file you put in the s4tools folder by hand stops the deploy instead of disappearing.

## One-time setup

### 1. On the web host

1. **https:** the domain needs an SSL certificate; the site must load over https.
2. **The folder:** create a folder for the site inside the domain's web root, e.g. `s4tools`. The site will be at `https://yourdomain.com/s4tools/`.
3. **An FTP account for the deploy,** with a long random password, whose home is that folder. It then sees only that folder, so the deploy can't reach anything else.
4. **The server's name:** the FTPS certificate belongs to the server, and the upload checks it, so use the host name the certificate is issued for. Your host lists the FTP server's name; if a deploy reports a certificate mismatch, the error names the right one.

### 2. In GitHub

In the repository, go to **Settings › Secrets and variables › Actions**. Under **Repository secrets** add:

| Secret | Value |
|---|---|
| `FTP_HOST` | the server's name from step 4 |
| `FTP_USER` | the FTP account's login |
| `FTP_PASSWORD` | its password |

Only if the FTP account's home is **not** the site's folder: add a repository **variable** (not a secret) `FTP_DIR` with the site's folder as that account sees it, e.g. `/www/s4tools`. The safety check stops the upload if that folder holds anything that isn't part of s4tools.

Optional: a secret `SITE_SNIPPET` holds HTML of your own, such as links to your website, that the deploy adds at the end of every page's body. It stays in the secret, so it never appears in the code. A script in it can place links in a page's header (`#hdr` in the app, `body > header` on the guide pages) and style them with the app's colours (`var(--ink)`, `var(--rule)`…). Without the secret, nothing is added. The privacy notice (`docs/privacy.html`) says the snippet only places a Ko-fi link, which loads nothing until it is clicked: keep it to plain links like that, or change the notice with it.

### 3. Run it

Push to `main`, or open **Actions › Deploy to the website › Run workflow**. Until the three secrets exist, the workflow skips the upload with a notice.

## When something fails

- **Certificate errors** (`certificate verification failed`, `hostname mismatch`): `FTP_HOST` isn't a name the server's certificate covers. The error lists the names it does cover; set `FTP_HOST` to one of them. It's the same machine, with the same FTP account and password.
- **Login failed:** check `FTP_USER` (some hosts want the full `name@domain` form) and the password.
- **"holds files that aren't part of s4tools":** the safety check stopped the upload before anything changed. Either the target is the wrong folder (point the FTP account at the site's own folder, or set `FTP_DIR`), or the folder has files you added. Move them out of it.
- **The page shows an old version:** reload once. The `.htaccess` makes browsers check for new files on each visit.
- **A redirect loop** after the first deploy: the domain is behind a proxy that talks plain http to the server. Set the proxy to use https to the server too, or remove the https lines from `htaccess`.

## The link picture

`docs/img/card.png` is the picture a shared link shows. The four pages name it, and themselves, by full `https://slywriter.net/s4tools/` addresses in their `<head>`: change those to serve the site elsewhere.

It is a screenshot of the app itself, 1200 × 630 and under 300 KB: the Plugins view in the Black theme, cut down to six cards' pictures and names (S4T SYNTH, FM, DRUM, TAPE, RING and VERB) under the app's mark, the name and one line, "Free browser tools and 21 plugins for the Torso S-4". Only s4tools' own artwork goes in it, never Torso's photos. The title and `og:title` of `index.html` and the four pages' `og:image:alt` say 21 too, so when the pack or the app's look changes, take the picture again and change those.

To take it, serve the repository (`python tools/devserver.py 8765 .`) and run `python tools/shots.py`: headless Chrome or Edge lays the Plugins view out as below and writes `docs/img/card.png`, and `docs/img/plugins-view.jpg` (the README's picture of the Plugins view, 1600 × 900) beside it; `--line` changes the line. By hand: open the Plugins view in Chrome at 1200 × 630, in the Black theme. With the developer tools, hide everything but those six cards, and in each card everything but its picture and name. Set the cards in three columns, in that order, 8 px apart, with their names at 17 px. Above them, 40 px up, put the mark at 62 px square beside the name in Plex Mono Light at 50 px, and under that, 22 px down, the line in Plex Sans at 30 px in the second ink colour (`--ink2`). Keep 52 px left and right, centre it all top to bottom, and capture the page once every picture is drawing.
