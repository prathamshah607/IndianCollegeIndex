# UI guide

How every page on the site should look, read and behave. Read this before you add or change a page, a template or
CSS. It applies to people and to AI tools (Codex, Claude) alike.

The model is **GOV.UK** and its [Design System](https://design-system.service.gov.uk/): plain, text-first,
task-first, accessible, boring on purpose. We are not a government site and must never look like one (see
"What we are not"), but we borrow its discipline.

The audience is a **high-school student or a parent**, probably on a cheap phone, on a slow connection, choosing a
college. They arrive with one job. Our job is to get them to the figure they came for in as few taps as possible.

**The test for any change:** does it help someone get to a number faster or understand it better? If not, leave it out.

Where the CSS and this guide disagree, this guide is the intent and the CSS is a bug (see "Known gaps" at the end).

---

## 1. Principles

1. **Start with the user's job.** People come to find a college, see its numbers, compare, rank, or browse by
   subject or state. Every page has one main job. Put it first.
2. **Search first.** The college search box is the front door. Most people already know a name. Every search box on
   the site uses `site/static/search.js` (section 10), so all of them understand the same spellings and short forms.
3. **Do the hard work to make it simple.** If something needs explaining, rewrite it or explain it next to the
   figure. Do not add a decoration to make it feel finished.
4. **Plain beats clever.** Use the standard element: a link, a list, a table, a button. Do not invent a new pattern
   when an existing one in `site.css` works.
5. **Mobile first.** Design the phone layout first (single column, big tap targets). The desktop layout is its own
   layout, not a stretched phone page. One exception: `/rank/` is laptop-first.
6. **Fast.** No web fonts, no frameworks, no animation libraries. Tiny CSS. JavaScript only where the page cannot
   work without it (compare, map, rank, the state-page switch, search suggestions). Every page must work and read without JS wherever it can.
7. **Show the data as it is.** We publish what NIRF and AISHE report. We do not correct it, rank it by our own
   score, or comment on it (section 8).
8. **Consistency over taste.** A new page should look like it was made by the same person as the old ones.

---

## 2. Layout

- **One column on phones.** Nothing sits side by side below 60rem unless it is a row of short items (nav links,
  chips, two stat tiles).
- **One thread per page.** Reading order top to bottom is the order of importance. No sidebars on phones; on desktop a
  narrow side column is allowed only for "related" links (`.page` layout).
- **Line length.** Body text should not run wider than about 75 characters. Wrap long prose in a column; tables and
  lists can be wider.
- **Page skeleton** (from `base.html`): burgundy header with name, search and nav → breadcrumbs (except home) → one
  `<h1>` → content → grey footer. Do not add a hero, a banner, or a second header. The one exception is the home page's brand block (below).
- **Spacing is steady.** Use the existing gaps (`.4rem`, `.6rem`, `.8rem`, `1rem`, `2rem` between sections).
  `h2` already gets a rule above it; do not add extra dividers.
- **Home page order:** one-line promise → the big search (80% wide and centred from 60rem up, full width on phones,
  with suggestions) → task buttons (Rank, Compare, Map; `.btn`, outlined, secondary) → browse by subject → browse by
  state → "Good to know". The brand block sits above the search box and below the header: eyebrow (independent · free · no adverts) →
  the question as `<h1>` → two or three sentences on what we are and why → three short pledges (as filed, every number
  has a source, numbers not verdicts; stacked on phones, three columns from 60rem; plain text, gold rule above, no
  icons, no cards) → one muted line of scope. Plain words, no slogans, no opinion on colleges. Only the home page
  gets branding; every other page stays utilitarian. Do not add more above the search box.
- **No tabs that hide content, no carousels, no auto-playing anything, no popups, no cookie banner** (we set no
  cookies and run no trackers; keep it that way).

## 3. Colour

Four colours, **ranked**, plus plain neutrals. The rank tells the reader what a thing is for. Values live in `:root`
in `site.css`; use the variables, never a new hex. Look: a university prospectus (burgundy, navy, a little gold),
not an app.

| Rank | Colour | Variable | Value | Used for |
|---|---|---|---|---|
| 1 | Burgundy | `--accent` | `#6b1b30` | Header band, primary buttons (Search, Go), selected chip and tab, **the college's own marker** on a peer strip |
| 2 | Navy | `--navy` | `#002147` | Structure: section rules (`h2`), the bar on the explanation box, the reference marker, main pie slice |
| 3 | Blue | `--data` / `--link` | `#2f6db0` / `#1b4b8a` | Supporting data: chart bars, map dots. Links use the darker `--link` (8.7:1 on white) |
| Trim | Gold | `--gold` | `#c9a227` | The 4px rule under the header. Nothing else without asking |

Neutrals: body text `--text` `#16202e`; secondary text `--muted` `#4d5668`; rules `--line` `#d5dae3`; quiet
backgrounds (stat tiles, table heads, footer) `--soft` `#eef3f9`; explanation box `--good-bg` `#eef1f7` (`.say`,
barred in navy); caution box `--note-bg` `#faf3e0` (`.note`).

Rules:

- **Use the rank.** If it is the thing to press or the thing to look at, burgundy. If it organises the page, navy.
  If it is a figure shown in support, blue. Do not use burgundy for decoration or for whole panels.
- **Gold is trim, never a figure.** It must not appear on list tiles, tabs, ranks, badges or any number. Gold on a
  college would read as a medal, which breaks section 8. The one gold chart slot (`Did not graduate on time`) is
  a series colour, not an award.
- **Chart pairs:** burgundy and navy are almost the same lightness (1.4:1). Never put them side by side as two
  series. Charts use blue + burgundy, or blue + grey. Text on burgundy or navy fills is white.
- **Colour is never the only signal.** Always pair it with text.
- **No red/green for figures, ever.** A salary going down is not "red". Colour must never read as approval or
  disapproval of a college (section 8). Burgundy is not "bad" and blue is not "good": it is rank of role, not of
  merit. There is no green on the site.
- **Contrast:** text must meet WCAG AA (4.5:1). `--muted` on white is the lightest grey allowed for text. Do not
  put grey text on a tinted background without checking.
- **No gradients, no glow, no translucent "glass", no coloured shadows.** (The peer strip track is plain grey.)
- **Dark mode:** not supported. Do not half-build it.

## 4. Typography

- **System font stack only** (`system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif`). GOV.UK uses
  one plain sans font, so do we. No web fonts, no second typeface, no serif display font for headings.
- **Size:** 17px body on phones, 18px on large screens. Never smaller than `.88rem` for anything a user must read.
  Small print (`.source`, `small`, footer) is `.9rem` and above.
- **Headings:** `h1` is `1.6rem` on phones, `2.1rem` on large screens. Normal-to-bold weight (the default), normal
  letter-spacing. **No negative letter-spacing, no `clamp()` display sizes, no headline bigger than 2.1rem.**
- **Sentence case** for every heading, button and label ("Browse by subject", not "Browse By Subject"). Proper
  nouns keep their capitals.
- **One `<h1>` per page**, then `h2`, then `h3`. Do not skip levels to get a size; fix the size in CSS.
- **Left-aligned text.** No centred paragraphs. No justified text. Numbers in table columns are right-aligned with
  `tabular-nums`.
- **Bold** is for the figure or the term that matters. No italics for emphasis, no underlines except links.
- **No ALL CAPS** for labels, kickers or "eyebrows" (see section 9).
- **Links:** blue, underlined, always. The link text says where it goes ("Rank colleges by any figure"), never
  "click here" or "read more". Do not strip underlines from links inside text.

## 5. Components (use these, in this way)

Use what exists in `site.css`. If you need something new, ask first (section 10).

| Need | Use | Notes |
|---|---|---|
| Search | `.search` form: one input, one button | Label it (`aria-label` or a visible label). Input has a visible border. No search icon button without text. |
| Search with suggestions | `.finder` + `.suggest` (home page) | Search over every institution in India. Up to 8 suggestions, then "See all N matches". Suggestions are `role="option"` rows with arrow-key, Enter and Escape support. No shadow. Without script the form opens `/colleges/`. |
| Main action | `button.go` or `.search button` | One primary button per view. Blue fill, white text, label says what happens ("Search", "Compare"). |
| List of destinations | `.links` (rows with a bold link and a grey line under it) | `.links.cols` is 2 columns on large screens, `.cols3` is 3 (used for states). Rows are at least 44px tall. |
| Short filters/shortcuts | `.chips` | For a small set (years, categories). Not for 36 states: use `.links`. |
| Key figures | `.stats` / `.stat` | A number and a label. Max 4. No icons, no trend arrows. |
| Table of figures | `table.stack` | Becomes cards on phones with `data-label` on every cell. Wide filings use `.wide` inside `.scroll` with the first column frozen. |
| Ranked list | `ol.rank` | Position, name, value. |
| Explaining a figure | `.say` (explanation) or `.note` (caution) | One or two sentences. Not decoration. |
| Hide detail | `details`/`summary` | Only for long secondary material. Never hide a main figure or a caveat in one. |
| Page trail | `.crumbs` | On every page except home. |

Component rules:

- **Tap targets are at least 44px** (`--tap`), with space between them.
- **Forms:** label above the field, one question per field, no placeholder as the only label, inputs have a visible
  border (not just a background tint), `font: inherit` so iOS does not zoom.
- **Buttons look like buttons, links look like links.** Do not style a link as a button or the reverse.
- **Tables:** header row in `--soft`, thin horizontal rules only, no zebra stripes, no vertical borders, no
  shadows. Say the unit in the header or cell ("₹ lakh", "students"). Missing data is a plain "Not reported", never
  a blank, a zero, or a dash with no explanation.
- **Charts:** plain SVG from `charts.py`, one colour, labelled axes, and the numbers available as a table next to
  or under the chart. No 3D, no pie charts for more than 3 slices, no animation.
- **Borders and corners:** 1px `--line` borders, `6–8px` corner radius at most. No drop shadows (the single
  `box-shadow` used for the frozen table column is a 1px rule, not a shadow).

## 6. Content (how the words should read)

GOV.UK's content rules apply here, because our readers are 16-year-olds and their parents.

- **Plain English.** Aim for a reading age of about 9–12. Short words, short sentences (about 20 words or fewer).
- **Say what the page is in the first line.** Front-load: put the important word first.
- **Explain the term once, next to the figure.** "Median salary" gets one sentence ("the middle salary: half the
  placed students got more, half got less"). Link to `/how-to-read/` for more.
- **Use "you" sparingly and never "we're thrilled".** No marketing voice: no "unlock", "empower", "seamless",
  "discover", "journey", "your future starts here", "made easier", "a clearer view", "look beyond the rank".
- **Active voice, present tense.** "The college reported 612 students placed."
- **Numbers:** use the figure, with its unit and year. Indian digit grouping for rupees and counts (`indian`
  filter). Dates as "15 December 2026". Say "₹8.2 lakh", not "8.2L".
- **Don't repeat yourself.** One intro sentence, not three paraphrases of it.
- **Source on every figure.** Each figure links to the college's own filing, or says where it came from.
- **Buttons and links are verbs or clear nouns.** "Compare colleges", "Search", "See the filing".
- **No emoji, no exclamation marks, no rhetorical questions** (the home page's question headline is the one
  existing exception, because it names the site's whole purpose).

## 7. Accessibility (not optional)

Target: **WCAG 2.2 AA**, the standard GOV.UK services must meet.

- Every page works with the keyboard alone, in a sensible order, with a **clearly visible focus state** on every
  link, button and input (3px outline, high contrast; see "Known gaps").
- Use real elements: `<button>`, `<a>`, `<label>`, `<table>` with `<th>`, lists for lists. Landmarks: `header`,
  `nav` (with `aria-label`), `main`, `footer`.
- Text can be zoomed to 200% with no loss of content and no sideways scrolling (except the frozen-column tables
  inside `.scroll`).
- Images and charts have a text alternative; a chart always has its table.
- `lang="en-IN"` on the page. Page `<title>` is unique and says what the page is.
- No content that appears only on hover. No information in colour alone. No motion; respect
  `prefers-reduced-motion` if any is ever added.
- Test: tab through the page; zoom to 200%; read it with the stylesheet off. It should still make sense.

## 8. Tone about colleges: numbers, not opinions

- State figures and positions as numbers ("higher than 70% of other colleges that reported a number").
- **Never** write or style anything as a judgement: no "best", "top", "good", "poor", "improved", "recommended".
- **No red/green, no up/down value arrows, no stars, no badges, no composite score of our own.**
  One exception, chosen by the owner on 15 December 2026: `/rank/` can order colleges by their **average position** across
  the figures the visitor picked. It is a plain average with equal weights, never a weighted or hidden score, and every
  row shows each figure's value and position beside it so the sum can be checked. The visitor can switch to "first figure
  only" or "top N on every figure" instead.
- **Do not fix, hide or soften government data.** If a figure looks odd, show it as reported (a neutral flag that it
  differs between filings is allowed; a correction is not). See [Things to watch](README.md#things-to-watch).
- No admissions advice, cutoffs or "chances". The site compares what colleges reported; it does not tell anyone
  where to apply.
- The footer disclaimer stays on every page: figures are self-reported, not audited, and the site is not part of
  NIRF or the Government of India.

---

## 9. Anti-AI-slop rules

"AI slop" is the generic look that appears when a tool fills in design by default: it signals "modern" without
helping anyone. Every item below is **banned**. If a change contains any of these, remove it before committing.
(Compiled from published catalogs of AI design tells, plus what Codex produced for the first landing page.)

### Layout and structure
- ❌ A **hero section** (the home page's brand block is the single allowed exception): a giant headline, a subheading, a CTA row, and a "stats panel" beside it.
- ❌ **Three-or-four equal cards** in a row with an icon, a title and a sentence each.
- ❌ **Cards inside cards**, or every group of content wrapped in a rounded, bordered, shadowed box.
- ❌ The **template page order**: hero → feature cards → testimonials → "get started" band → footer.
- ❌ **Split sections** with a big heading on the left and a paragraph on the right ("section heading + blurb").
- ❌ **Numbered section labels** like "01 / By category", step counters, or "Step 1 of 3" on a page that is not a
  real multi-step form.
- ❌ **Bento grids**, masonry grids, and uneven "dashboard-style" tile layouts.
- ❌ **Sticky or floating** call-to-action bars, chat bubbles, "back to top" circles.

### Type
- ❌ **Eyebrows and kickers**: a small ALL-CAPS, letter-spaced label above a heading ("EXPLORE", "FIND YOUR STARTING
  POINT"), with or without a dot before it.
- ❌ **Oversized, tightly tracked headlines** (negative `letter-spacing`, `clamp()` up to 5rem, `line-height: 1`).
- ❌ **Web fonts** of any kind, especially the usual set: Inter, Poppins, DM Sans, Space Grotesk, Geist, Syne,
  Fraunces, Instrument Serif, Playfair. We use the system stack.
- ❌ **Gradient text**, rainbow text, or a highlighted "key word" in a headline.
- ❌ Mixing a display serif with a sans "for contrast". One typeface family.

### Colour and effects
- ❌ **Gradients** of any kind, mesh/blur blobs, glow, noise textures, grid or dot backgrounds.
- ❌ The **purple/indigo-to-blue** palette, neon on dark, and **teal/sage "calm wellness"** tinted panels. We are
  burgundy, navy and blue on white (section 3).
- ❌ **Soft drop shadows** under cards and search boxes ("elevated" surfaces); **glassmorphism**; frosted blur.
- ❌ **Pill-shaped everything** and 16px+ rounded corners. Radius stays at 6–8px.
- ❌ **Hover lifts**, scale-ups, shimmer, pulsing dots, fade-in-on-scroll, parallax, animated counters.
- ❌ **Dark mode toggles** and "theme" switchers.

### Icons and ornament
- ❌ **Icon circles** or icon tiles ("↗" in a round pastel badge, a emoji in a rounded square).
- ❌ **Decorative arrows and glyphs** on links and buttons ("→", "↗", "⌁", "✦", "›" on every row). Plain link text
  is enough; the underline says it is a link.
- ❌ **Emoji** as bullets, headings or icons. **Stock illustrations**, abstract shapes, and AI-generated images.
- ❌ **Logo walls**, trust badges, "as seen in", fake testimonials, star ratings, "join 10,000 students".

### Words
- ❌ **Marketing copy:** "Look beyond the rank", "A clearer view of college data", "made easier to explore",
  "unlock", "elevate", "seamless", "empower", "discover", "your journey", "all in one place".
- ❌ **Taglines that explain nothing.** The first paragraph says what is on the site and where the data came from.
- ❌ **Three-part rhythm lists** ("Fast. Free. Simple.") and rhetorical flourishes.
- ❌ **Placeholder-feeling content** (round numbers, "Lorem", "John Doe", "Acme"). Every number on the site is real
  and sourced.
- ❌ **Em-dash-heavy, "it's not X, it's Y" prose.** Write it the way you would say it to a parent.

### Process
- ❌ **Adding "polish" no one asked for.** If the user asked for a list, ship a list.
- ❌ **Redesigning a page you were asked to fix.** Change what was asked. Do not restyle neighbours.
- ❌ **A new colour, font, radius or shadow** without updating this guide first.

### The five-second check
Before you finish, look at the page and ask:
1. Could this page be for any product at all? (If yes, it is slop. Ours is about colleges and figures.)
2. Can I find what I came for without reading marketing words?
3. Is there anything on the page whose only job is to look nice?
4. Would a 16-year-old on a ₹8,000 phone find it in two taps?
5. If I put this next to the college page, do they look like the same site?

---

## 10. Working rules for anyone (or any AI) changing the UI

- **Reuse before you add.** Look in `site/static/site.css` and `site/templates/macros.html` first. New CSS goes in
  `site.css`, using existing variables. Page-specific CSS files (`map.css`, `directory.css`, `rank.css`) are only for
  those tools.
- **Name classes for what they are** (`links`, `chips`, `stat`), not for one page (`home-hero-aside`). If the class
  name starts with the page name, you probably built a one-off.
- **No new JavaScript** on content pages. Compare, map, rank, the state pages, the Directory entry page, the A-Z page's
  "search every college" mode and the home-page search suggestions are the only JS pages.
- **One search.** Any box that finds a college must call `CollegeSearch` (`site/static/search.js`): `prepare` a name,
  `search` or `compile`/`score` a query. Do not write another matcher. To teach it a short form or an old city name,
  add a line to `SAME_WORD` in that file and a test to `check/test_search.js`. Run `node check/test_search.js`.
- **Build and look.** Build a D1 release and open its Cloudflare preview at phone width (about 375px) and at desktop
  width. Tab through the page and check it against section 9.
- **Ask before** adding a new component, a new colour, a new font, or a new top-level page or nav item. A new nav
  item needs a reason: the nav is already five items.
- **Do not touch the data text.** Layout and wording are ours; the figures are the government's.

---

## 11. Known gaps (CSS that does not yet meet this guide)

Checked against `site/static/site.css` on 15 December 2026:

- **Focus state:** only `.tabs a` has a visible focus outline. Links, buttons, inputs and `summary` have none beyond
  the browser default. Add one shared `:focus-visible` rule (3px outline in a colour that contrasts on both white and
  the burgundy header).
- **Visited links:** no distinct visited colour. GOV.UK uses one so people can see where they have been.
- **`prefers-reduced-motion`:** nothing animated today, so nothing needed; keep it that way.
- **Corner radius:** `.stack tr`, `details`, `.scroll`, `.toc` use 6–8px, `.chips` uses a 20px pill. The pill is the
  only exception allowed; do not add more.

---

## Sources

This guide borrows from, and where it differs on purpose says so:

- [GOV.UK Design System](https://design-system.service.gov.uk/): [type scale](https://design-system.service.gov.uk/styles/type-scale)
  and [paragraphs](https://design-system.service.gov.uk/styles/paragraphs) (19px body, sentence-case headings,
  left-aligned text); [start pages](https://design-system.service.gov.uk/patterns/start-using-a-service).
- [GOV.UK homepage history](https://gds.blog.gov.uk/2013/07/23/the-gov-uk-homepage-our-latest-version): task-first,
  search-first.
- Catalogs of AI design tells used for section 9:
  [AI Slop Pattern Catalog](https://cdn.jsdelivr.net/npm/pixelslop@0.3.8/dist/skill/resources/ai-slop-patterns.md),
  [AI Slop Fonts and Gradients](https://www.925studios.co/blog/ai-slop-design-tells),
  [Spot the Slop](https://world.hey.com/kostac/spot-the-slop-a-ui-designer-s-guide-to-fixing-ai-defaults-4c448c9c),
  [Anti AI slop ban list](https://github.com/Laith0003/ux-skill/wiki/Anti-AI-slop-ban-list).

We do not use GOV.UK's logo, crown, colours or GDS Transport font (it is licensed for government services only).
We take the discipline, not the identity.

## What we are not

We are **not** a government site. Do not use the crown, the GOV.UK colours or wordmark, or anything that suggests
the site speaks for NIRF, AISHE or the Government of India. The footer says so on every page.
