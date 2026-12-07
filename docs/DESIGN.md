# Design

s4tools should look like it belongs to the S-4. There are two sources. The app follows the S-4's own screen. The guide and the site follow Torso's web pages. Both were measured on 2026-12-07: the screen from 960 × 640 captures of an S-4 on OS 2.2.0, the pages from torsoelectronics.com.

## The S-4's screen (the app)

| Role | Value | In themes.css (Black) |
|---|---|---|
| Background | `#000000` | `--bg` |
| A cell | `#1a1a1a` | `--card` |
| A rule between rows | `#262626` | `--rule` |
| A bar's track | `#4b4b4b` | `--track` |
| Text and a bar's fill | `#d0d0d0` | `--ink` |
| What is live: the selection, the playing scene | `#2a8cd2`, black text on it | `--accent`, `--on-accent` |

- **One colour for what is live.** Everything else is grey on black. There is one accent per theme, and errors get their own red (`--err`). Every older token (`--ok`, `--learn`, `--warn`, `--t1` to `--t4`) now points at these.
- **Type.** The S-4's display font, Torso Display, is IBM Plex Mono Light renamed (OFL). The app uses IBM Plex Mono for labels and values, and IBM Plex Sans for sentences.
  - Labels are uppercase, with tracking of .03em.
  - Weight 300 for 16 px and up, 400 below that.
  - No bold anywhere in the S-4's language. Emphasis in a sentence is weight 500.
- **A cell.** It holds a name over a bar, and on the S-4 each is about a third of the cell's height. The S-4's cell is 226 × 69 px with 9 px padding: a 21 px cap height and a 22 px bar. The cell's corners are 3 px and the bar's 1 px.
  - A bipolar bar has a centre tick.
  - A stepped value is written next to the name, as the S-4 writes `1/8` in DIV's bar.
- **Lit and not lit.** Filled means on or picked. Outlined means off or waiting.
  - The track keys (△ □ ⬡ ○) are filled while their track is picked.
  - The Settings dot is filled blue when the S-4 answers, and an empty ring when something needs a look.
- **A page title.** An inverted rounded box (the track number, or an icon), then an uppercase word. The mark is that box with the four track keys in it.
- **Pictures.** White line art and diagonal hatching on black, as the S-4's device pages draw them.

## Torso's pages (the guide, the site)

- **Type.**
  - Sentence-case headings, weight 500, tracked tight (about −.02em at 52 px).
  - Short headings ("Capture and shape sound").
  - Small labels in a mono face. Torso uses Fragment Mono; we use Plex Mono.
- **Colour.**
  - Warm greys on Torso's site: `#343433`, `#7e7e7c`, `#cacac8`, `#eaeae9`, white.
  - One call-to-action colour (Torso's is `#0022b1`; ours is the theme's accent).
  - Links in the text colour, with a quiet underline.
- **Shapes.**
  - Soft rounded panels without strokes: 14 to 20 px corners, and 30 to 40 px on the big ones.
  - Product marks in an outlined rounded box.
  - A device chain: outlined boxes joined by one line. The Plugins view draws its four steps this way.

Torso's artwork (the device-chain drawing, product renders, the Aeonik face) is theirs. It is reference only and is not copied into s4tools.

## Themes

Black is the S-4's screen and White its light counterpart. The others (Paper, Night, Mono, Chalk, Slate, Meadow) keep the same rules with their own greys and one accent each. System picks White by day and Black after dark.
