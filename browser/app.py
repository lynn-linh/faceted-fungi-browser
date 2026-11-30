"""MycoBrowser: a faceted browser with integrated search, in Streamlit.

Run it from the Final Project folder (the repo root, where .streamlit/config.toml
holds the theme; Streamlit Community Cloud runs it from there too):
    pip install -r browser/requirements.txt
    streamlit run browser/app.py

Reads browser.tsv and tags_hierarchy.tsv (both written by build_browser.py)
and the photos in ../images. Any `facet: Name` column in browser.tsv becomes
a sidebar facet, so new facets (model predictions, clusters) show up
automatically once build_browser.py adds them.
"""
import base64
import html
import inspect
import io
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
TSV = HERE / "browser.tsv"
HIER = HERE / "tags_hierarchy.tsv"
IMG_DIR = HERE.parent / "images"
LOGO = HERE / "assets" / "logo.png"
FONT_DIR = HERE / "assets" / "fonts"  # IBM Plex Mono (SIL Open Font License)
FAVICON = HERE / "assets" / "favicon.png"  # white mushroom on brown, for the browser tab

# Facets whose values have a natural order; all others are listed by count.
VALUE_ORDER = {
    "Photographic purpose": ["Placing the mushroom", "Examining the specimen", "Watching change over time"],
    "Life stage": ["Young", "Prime", "Mature"],
    "For art or science": ["Art", "Science"],
    "Season": ["Spring", "Summer", "Fall", "Winter", "Unknown"],
    # wild habitats first, then built / indoor settings (values not listed go last)
    "Habitat / setting": ["Oak woodland", "Redwood forest", "Mixed evergreen forest", "Chaparral",
                          "Urban", "Residential", "Kitchen", "Campus", "Fungus fair", "Mixed"],
}
# Facet names as shown in the app (browser.tsv keeps the original column names).
FACET_LABELS = {"Photo purpose": "Photographic purpose", "Artistic v scientific": "For art or science"}
# Small note shown at the top of a facet's filter menu.
FACET_NOTES = {"Photographic purpose": "202 assignment labeling (HW 2–4)"}
# Facets that don't get a filter menu (they still appear in details / Overview).
FILTER_HIDE = {"Source", "Photographic purpose"}
# Overview of results: charts left out, and the chart order (others follow).
OVERVIEW_HIDE = {"Species", "Source"}
OVERVIEW_FIRST = ["Photographic purpose", "Habitat / setting", "Edibility", "Life stage",
                  "For art or science", "Season", "Year"]
# Season from the month a photo was taken, with a Material Symbols line icon.
# Northern-hemisphere meteorological seasons (Dec–Feb is winter); nearly all
# the photos are from the Pacific Northwest. Photos with no date are "Unknown".
SEASONS = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
           6: "Summer", 7: "Summer", 8: "Summer", 9: "Fall", 10: "Fall", 11: "Fall"}
SEASON_ICONS = {"Winter": "ac_unit", "Spring": "local_florist", "Summer": "sunny", "Fall": "eco"}


def season_of(date):
    try:
        return SEASONS[int(date[5:7])]
    except (ValueError, KeyError, TypeError):
        return "Unknown"

# Facets shown as colored badges on each card. ACTIVE_BADGES join them only
# while that facet is being filtered on (e.g. tick "Edible" and every card
# shows its edibility).
BADGES = {"Life stage": "green", "Habitat / setting": "blue"}
ACTIVE_BADGES = {"Edibility": "orange", "For art or science": "purple", "Season": "teal"}
COLS = 4             # cards per row

st.set_page_config(page_title="MycoBrowser",
                   page_icon=str(FAVICON) if FAVICON.exists() else "🍄", layout="wide")

# Fonts: IBM Plex Mono for the page title and photo titles, Chivo for
# everything else. Both are bundled in assets/fonts (SIL Open Font License)
# and embedded in the CSS, so they work offline (no Google Fonts request).
FONT_FILES = [  # (family, file stem, weight, style)
    ("IBM Plex Mono", "ibm-plex-mono-latin-400-normal", 400, "normal"),
    ("IBM Plex Mono", "ibm-plex-mono-latin-500-normal", 500, "normal"),
    ("IBM Plex Mono", "ibm-plex-mono-latin-600-normal", 600, "normal"),
    ("Chivo", "chivo-latin-400-normal", 400, "normal"),
    ("Chivo", "chivo-latin-400-italic", 400, "italic"),
    ("Chivo", "chivo-latin-500-normal", 500, "normal"),
    ("Chivo", "chivo-latin-600-normal", 600, "normal"),
    ("Chivo", "chivo-latin-700-normal", 700, "normal"),
    ("IBM Plex Serif", "ibm-plex-serif-latin-400-italic", 400, "italic"),  # species names
    ("IBM Plex Serif", "ibm-plex-serif-latin-400-normal", 400, "normal"),  # "sp." in names
]
MONO = "'IBM Plex Mono', ui-monospace, Menlo, monospace"
SANS = "'Chivo', system-ui, -apple-system, sans-serif"


def _font_faces():
    css = []
    for family, stem, weight, style in FONT_FILES:
        f = FONT_DIR / f"{stem}.woff2"
        if f.exists():
            b64 = base64.b64encode(f.read_bytes()).decode()
            css.append(f"@font-face {{ font-family: '{family}'; font-style: {style}; "
                       f"font-weight: {weight}; font-display: swap; "
                       f"src: url(data:font/woff2;base64,{b64}) format('woff2'); }}")
    # Chivo for all app text. Streamlit's icons (expander arrows, the dialog's
    # close button, help "?") are drawn with an icon font, so they're excluded.
    # body-wide (not just .stApp) so pop-ups, dropdown menus and tooltips get it too.
    css.append(f"body, body *:not([data-testid='stIconMaterial']):not([class*='material']):not(svg):not(svg *)"
               f" {{ font-family: {SANS}; }}")
    # Chivo runs wider than Streamlit's default font; shrink sidebar filter
    # labels a touch so values like "Mixed evergreen forest (49)" fit.
    css.append("[data-testid='stSidebar'] [data-testid='stCheckbox'] label p,"
               "[data-testid='stSidebar'] [data-testid='stCheckbox'] label div"
               " { font-size: 0.88rem; }")
    # Streamlit truncates long checkbox labels with "…"; let them wrap instead.
    css.append("[data-testid='stSidebar'] .stMarkdownEllipsis,"
               "[data-testid='stSidebar'] .stMarkdownEllipsis p"
               " { white-space: normal !important; overflow: visible !important;"
               " text-overflow: clip !important; }")
    return "\n".join(css)


st.markdown(f"<style>{_font_faces()}</style>", unsafe_allow_html=True)

# Colors for the custom HTML below, per theme. The themes themselves are set in
# .streamlit/config.toml. st.context.theme picks the starting palette; the
# header script then tags <html data-myco-theme="light|dark"> from the page's
# real background, so these colors switch the instant the theme does.
PALETTES = {
    "light": {"--accent": "#8B5A2B", "--text": "#2E2A24", "--muted": "#7A736A", "--faint": "#9A9188",
              "--b-orange-bg": "#FBE6D4", "--b-orange-fg": "#A4501A",
              "--b-green-bg": "#E2EFDC", "--b-green-fg": "#3B6B2E",
              "--b-blue-bg": "#E0E9F4", "--b-blue-fg": "#2D5986",
              "--b-purple-bg": "#ECE6F5", "--b-purple-fg": "#5B3F8C",
              "--b-teal-bg": "#DDEFEC", "--b-teal-fg": "#1F6159", "--logo-filter": "none",
              # cursor trail colors, from the portfolio's palette
              "--t-moss": "#7CB357", "--t-sprout": "#B5DC84", "--t-persimmon": "#D9542B",
              "--t-sky": "#74C3D9"},
    "dark": {"--accent": "#C9894F", "--text": "#ECE4D8", "--muted": "#B0A699", "--faint": "#8E8579",
             "--b-orange-bg": "#45301E", "--b-orange-fg": "#F2B680",
             "--b-green-bg": "#2B3A26", "--b-green-fg": "#AED69F",
             "--b-blue-bg": "#24324A", "--b-blue-fg": "#AEC8EA",
             "--b-purple-bg": "#352B47", "--b-purple-fg": "#CDB8F0",
             "--b-teal-bg": "#1F3A37", "--b-teal-fg": "#9FDCD2",
             "--logo-filter": "brightness(1.9) saturate(0.8)",
             "--t-moss": "#7FBF6A", "--t-sprout": "#A9D680", "--t-persimmon": "#EF7046",
             "--t-sky": "#7CCBE0"},
}
_theme = getattr(getattr(st.context, "theme", None), "type", None)
PALETTE = PALETTES["dark" if _theme == "dark" else "light"]


def _vars(p):
    return " ".join(f"{k}: {v};" for k, v in p.items())


st.markdown("<style>:root { " + _vars(PALETTE) + " } "
            + "".join(f':root[data-myco-theme="{name}"] {{ {_vars(p)} }} ' for name, p in PALETTES.items())
            + ".app-header img { filter: var(--logo-filter); }</style>", unsafe_allow_html=True)

# Card layout: every card is the same height. The title is one line, badges
# get a fixed two-row box, and the caption is clamped to two lines (hover a
# card's text to see the full caption).
st.markdown("""
<style>
/* Even ~10px gaps on cards: photo → title → pills → caption. The negative
   top margin offsets Streamlit's 1rem gap between the photo and the text. */
.card-text { margin: -0.35rem 0 0.6rem; }
.mono { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important; }
.card-title, .card-title * { font-family: 'IBM Plex Serif', Georgia, serif !important; font-style: italic;
              font-weight: 400 !important; font-size: 1rem; letter-spacing: 0; white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; line-height: 1.5; }
.card-badges { min-height: 1.5rem; margin: 0.6rem 0 0.6rem;
               display: flex; flex-wrap: wrap; align-content: flex-start; gap: 0.3rem; }
.card-badges span { font-size: 0.78rem; line-height: 1.4; padding: 0.1rem 0.5rem;
                    border-radius: 0.5rem; white-space: nowrap; }
.b-orange { background: var(--b-orange-bg); color: var(--b-orange-fg); }
.b-green  { background: var(--b-green-bg); color: var(--b-green-fg); }
.b-blue   { background: var(--b-blue-bg); color: var(--b-blue-fg); }
.b-purple { background: var(--b-purple-bg); color: var(--b-purple-fg); }
.b-teal   { background: var(--b-teal-bg); color: var(--b-teal-fg); }
.card-badges .msym { font-size: 1.05em; vertical-align: -0.15em; margin-right: 0.15rem; }
.card-cap { font-size: 0.875rem; color: var(--muted); line-height: 1.4;
            height: 2.8em; overflow: hidden; display: -webkit-box;
            -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.app-header { display: flex; align-items: center; gap: 1rem; margin-bottom: 0.2rem; }
.app-header img { height: 84px; }
.app-header h1, .app-header h1 * { margin: 0; padding: 0; font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
                 font-weight: 600; letter-spacing: -0.02em; font-size: 2.75rem; line-height: 1.2; color: var(--text); }
/* Species names: IBM Plex Serif italic, everywhere they appear. In the
   sidebar the Species values are markdown-italic, so style the <em>. */
body .sp, .card-title .sp, .detail-title .sp,
[data-testid='stSidebar'] [data-testid='stCheckbox'] label em {
    font-family: 'IBM Plex Serif', Georgia, serif !important; font-style: italic;
    font-weight: 400 !important; letter-spacing: 0; }
/* "sp.", "var." etc. stay upright, in the same serif */
body .sp .sp-rank, .card-title .sp .sp-rank, .detail-title .sp .sp-rank {
    font-family: 'IBM Plex Serif', Georgia, serif !important; font-style: normal; }
/* Welcome guide (dialog): corpus facts, then a miniature photo card whose
   parts line up with numbered notes. Each card part and its note share a
   grid row; .mini-frame spans the rows and draws the card's border. */
.guide-facts { font-size: 0.92rem; color: var(--muted); line-height: 1.7; margin-bottom: 1rem; }
.guide-facts b { color: var(--text); font-weight: 600; }
.guide-facts a { color: inherit; }
.guide { display: grid; grid-template-columns: 215px 1fr; column-gap: 2.25rem; align-items: center; }
.mini-frame { grid-column: 1; grid-row: 1 / 5; align-self: stretch; border-radius: 0.6rem;
              border: 1px solid color-mix(in srgb, var(--muted) 35%, transparent); }
.mini-part { grid-column: 1; padding: 0 0.7rem; }
.mini-part.photo { padding-top: 0.7rem; }
.mini-part.photo img { width: 100%; aspect-ratio: 1; border-radius: 0.5rem; display: block; }
.mini-part.cap { padding-bottom: 0.7rem; }
.mini-part .card-title { color: var(--text); margin-top: 0.35rem; }
.mini-part .card-badges { margin: 0.2rem 0 0.3rem; }
.guide-note { grid-column: 2; font-size: 0.9rem; color: var(--muted); line-height: 1.45;
              display: flex; gap: 0.55rem; align-items: baseline; }
.guide-note b { color: var(--text); font-weight: 600; }
.guide-num { flex: none; width: 1.3rem; height: 1.3rem; border-radius: 50%; display: inline-grid;
             place-items: center; font-size: 0.72rem; font-weight: 600; color: var(--accent);
             border: 1px solid var(--accent); position: relative; }
/* A leader line from each number back into the card part it describes:
   across the column gap and a little past the card's border, ending in a dot. */
.guide-num::before { content: ''; position: absolute; top: 50%; right: calc(100% + 1px);
             width: calc(2.25rem + 0.6rem); border-top: 1px solid var(--accent); }
.guide-num::after { content: ''; position: absolute; top: calc(50% - 2.5px);
             right: calc(100% + 2.25rem + 0.6rem - 2px); width: 5px; height: 5px;
             border-radius: 50%; background: var(--accent); }
.guide-tips { font-size: 0.9rem; color: var(--muted); line-height: 1.6; margin-top: 1.1rem; }
.guide-tips b { color: var(--text); font-weight: 600; }
.site-footer { margin-top: 2.5rem; padding-top: 1rem; text-align: center; font-size: 0.82rem; color: var(--muted);
               border-top: 1px solid color-mix(in srgb, var(--muted) 22%, transparent); }
.site-footer a { color: inherit; }
.st-key-guide_btn button { min-height: 0; }
/* Sidebar "Clear all": a quiet underlined text link, not a button */
.st-key-clear_all_link button { min-height: 0; padding: 0; }
.st-key-clear_all_link button p { text-decoration: underline; text-underline-offset: 3px;
                                  font-size: 0.85rem; color: var(--muted); }
.st-key-clear_all_link button:hover p { color: var(--text); }
/* Photo details: hide the pop-up's own title visually (kept for screen
   readers); the name is shown large above the table, aligned with it. */
[data-testid="stDialog"]:has(.detail-body) h2 {
    position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.detail-name, .detail-name * { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
    font-size: 2rem; font-weight: 600; line-height: 1.2; letter-spacing: -0.01em; color: var(--text);
    margin: 0 0 0.5rem; }
.detail-name .sp, .detail-name .sp * { font-family: 'IBM Plex Serif', Georgia, serif !important;
    font-style: italic; font-weight: 400; letter-spacing: 0; }
/* Photo details: fields in a two-column table */
.detail-table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.detail-table th, .detail-table td { text-align: left; vertical-align: top; padding: 0.45rem 0.5rem 0.45rem 0;
    border: none; border-bottom: 1px solid color-mix(in srgb, var(--muted) 22%, transparent); }
.detail-table th { width: 38%; font-weight: 600; color: var(--muted); font-size: 0.84rem; }
.detail-table td { color: var(--text); }
.detail-table tr:last-child th, .detail-table tr:last-child td { border-bottom: none; }
/* season sits on the same text baseline as the date */
.season { margin-left: 0.6rem; color: var(--muted); white-space: nowrap; }
.season .msym { vertical-align: -0.18em; margin-right: 0.2rem; }
/* ⓘ hover notes in the details table */
.tip { position: relative; display: inline-block; margin-left: 0.3rem; color: var(--faint); cursor: help;
       outline: none; }
.tip .msym { font-size: 1rem; vertical-align: -0.2em; }
.tip:hover, .tip:focus-visible { color: var(--accent); }
.tip::after { content: attr(aria-label); position: absolute; left: -0.4rem; bottom: calc(100% + 6px);
    z-index: 10; width: max-content; max-width: 14rem; padding: 0.4rem 0.6rem; border-radius: 0.4rem;
    background: var(--text); color: var(--bg-tip, #FBF8F3); font-size: 0.78rem; font-weight: 400;
    line-height: 1.35; white-space: normal; text-align: left; pointer-events: none;
    opacity: 0; transform: translateY(2px); transition: opacity 0.12s, transform 0.12s; }
:root[data-myco-theme="dark"] .tip::after { color: #1B1814; }
.tip:hover::after, .tip:focus-visible::after { opacity: 1; transform: none; }
.msym { font-family: 'Material Symbols Rounded' !important; font-size: 1.1em; line-height: 1;
        font-weight: 300; font-style: normal; font-feature-settings: 'liga'; }
.detail-id, .detail-id * { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
             font-size: 0.8rem; color: var(--muted); margin: -0.35rem 0 0.9rem; }
.card-title.untitled { color: var(--faint); font-style: italic; }
/* Clickable photo: a transparent button laid over each card's image opens
   the details dialog (Streamlit images can't take clicks themselves). */
[class*="st-key-photo_"] { position: relative; }
[class*="st-key-photo_"] img { transition: filter 0.15s; }
[class*="st-key-photo_"]:hover img { filter: brightness(0.88); }
[class*="st-key-open_"] { position: absolute !important; inset: 0; z-index: 2;
                          width: 100% !important; height: 100% !important; margin: 0 !important; }
[class*="st-key-open_"] div, [class*="st-key-open_"] button { width: 100% !important; height: 100% !important; }
[class*="st-key-open_"] button, [class*="st-key-open_"] button:hover,
[class*="st-key-open_"] button:active, [class*="st-key-open_"] button:focus {
    background: transparent !important; border: none !important; color: transparent !important;
    box-shadow: none !important; cursor: zoom-in; padding: 0 !important; }
[class*="st-key-open_"] button:focus-visible { outline: 3px solid var(--accent) !important; outline-offset: 2px; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- version compatibility
# Streamlit renamed several arguments across versions (e.g. use_container_width ->
# width="stretch"). These helpers pick whatever the installed version supports.
def _params(fn):
    try:
        return inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}


def stretch(fn):
    """Keyword args that make an element fill its column, for this Streamlit version."""
    p = _params(fn)
    if "width" in p and isinstance(p["width"].default, str):
        return {"width": "stretch"}
    if "use_container_width" in p:
        return {"use_container_width": True}
    if "use_column_width" in p:
        return {"use_column_width": True}
    return {}


HAS_HORIZONTAL = "horizontal" in _params(st.container)
dialog = getattr(st, "dialog", None) or getattr(st, "experimental_dialog")


# ---------------------------------------------------------------- data
@st.cache_data
def load(version):
    # version is the files' modification time, so editing and rebuilding
    # browser.tsv / tags_hierarchy.tsv invalidates the cache on the next rerun.
    df = pd.read_csv(TSV, sep="\t", dtype=str).fillna("")
    df = df.rename(columns={f"facet: {old}": f"facet: {new}" for old, new in FACET_LABELS.items()})
    # Season isn't labeled by hand: it comes from each photo's date. It goes
    # right after Year in the filter row.
    if "date" in df.columns and "facet: Season" not in df.columns:
        cols = list(df.columns)
        at = cols.index("facet: Year") + 1 if "facet: Year" in cols else len(cols)
        df.insert(at, "facet: Season", df["date"].map(season_of))
    facets = [c[len("facet: "):] for c in df.columns if c.startswith("facet: ")]
    vals = pd.DataFrame({
        f: df[f"facet: {f}"].map(lambda s: [v.strip() for v in s.split("|") if v.strip()])
        for f in facets
    })
    # tags_hierarchy.tsv lines look like "Facet: Parent > Child"; the top-level
    # parent groups the leaf value (two levels are shown in the sidebar).
    hier = defaultdict(dict)
    if HIER.exists():
        for line in HIER.read_text().splitlines():
            if ":" not in line or ">" not in line:
                continue
            facet, path = line.split(":", 1)
            parts = [p.strip() for p in path.split(">")]
            hier[facet.strip()].setdefault(parts[0], []).append(parts[-1])
    return df, facets, vals, dict(hier)


# BM25, matching HW4: same tokenizer, k1=1.2, b=0.75, idf = log(N/df).
TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def tokenize(text):
    return TOKEN_RE.findall(text.lower())


@st.cache_data
def bm25_index(texts):
    docs = [Counter(tokenize(t)) for t in texts]
    lens = [sum(d.values()) for d in docs]
    df = Counter(w for d in docs for w in d)
    return docs, lens, sum(lens) / len(lens), df


def bm25(query, texts, k1=1.2, b=0.75):
    docs, lens, avgdl, dfc = bm25_index(tuple(texts))
    n = len(docs)
    scores = [0.0] * n
    for w in set(tokenize(query)):
        if w not in dfc:
            continue
        idf = math.log(n / dfc[w])
        for i, d in enumerate(docs):
            tf = d.get(w, 0)
            if tf:
                scores[i] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * lens[i] / avgdl))
    return pd.Series(scores)


def highlight_html(text, query):
    """Escape text for HTML and bold the query words."""
    text = html.escape(text)
    words = set(tokenize(query))
    if not words:
        return text
    pat = r"\b(" + "|".join(re.escape(w) for w in words) + r")\b"
    return re.sub(pat, r"<b>\1</b>", text, flags=re.I)


def highlight(text, query):
    words = set(tokenize(query))
    if not words:
        return text
    pat = r"\b(" + "|".join(re.escape(w) for w in words) + r")\b"
    return re.sub(pat, r"**\1**", text, flags=re.I)


@st.cache_data(show_spinner=False)
def thumb(name, size=360):
    im = ImageOps.exif_transpose(Image.open(IMG_DIR / name)).convert("RGB")
    im = ImageOps.fit(im, (size, size))  # square crop keeps the grid even
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def full(name):
    im = ImageOps.exif_transpose(Image.open(IMG_DIR / name)).convert("RGB")
    im.thumbnail((1100, 1100))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


df, FACETS, VALS, HIERARCHY = load(
    (TSV.stat().st_mtime, HIER.stat().st_mtime if HIER.exists() else 0))
ALL_VALUES = {f: sorted({v for L in VALS[f] for v in L}) for f in FACETS}


def photo_id(r):
    return r.title.split(" · ", 1)[0]


def display_name(r):
    """Card/detail title without the photo ID: my notes, else the species, else ''."""
    if r.notes:
        return r.notes
    sp = r.get("facet: Species", "")
    return sp if sp and sp != "Not identified" else ""


# Rank words stay upright in a species name ("Mycena sp."); the rest is italic.
SP_RANKS = {"sp.", "spp.", "ssp.", "subsp.", "var.", "cf.", "aff.", "?", "??", "and", "on"}


def species_html(name, md=False):
    """Species name with the Latin words italicized (HTML, or markdown for widget labels)."""
    if not name or name == "Not identified":
        return name if md else html.escape(name)
    # group runs of Latin words so the spaces between them are set in the serif too
    runs = []
    for w in name.split():
        rank = w in SP_RANKS
        if runs and runs[-1][0] == rank:
            runs[-1][1].append(w)
        else:
            runs.append((rank, [w]))
    if md:
        return " ".join(" ".join(ws) if rank else f"*{' '.join(ws)}*" for rank, ws in runs)
    inner = " ".join(f'<span class="sp-rank">{html.escape(" ".join(ws))}</span>' if rank
                     else html.escape(" ".join(ws)) for rank, ws in runs)
    return f'<span class="sp">{inner}</span>'


def name_html(r):
    """display_name as HTML, with the species styling when the name is a species."""
    if r.notes:
        return html.escape(r.notes)
    name = display_name(r)
    return species_html(name) if name else ""


def vkey(f, v):
    return f"v::{f}::{v}"


def pkey(f, p):
    return f"p::{f}::{p}"


def selected(f):
    sel = {v for v in ALL_VALUES[f] if is_on(vkey(f, v))}
    for parent, kids in HIERARCHY.get(f, {}).items():
        if is_on(pkey(f, parent)):
            sel |= set(kids)
    return sel


def ordered(f, values, counts):
    if f in VALUE_ORDER:
        rank = {v: i for i, v in enumerate(VALUE_ORDER[f])}
        return sorted(values, key=lambda v: (rank.get(v, 99), v))
    if f == "Year":
        return sorted(values, key=lambda v: (v == "Unknown", v))
    if f == "Species":  # most-photographed first; "Not identified" last
        return sorted(values, key=lambda v: (v == "Not identified", -counts.get(v, 0), v))
    return sorted(values, key=lambda v: (-counts.get(v, 0), v))


# ---------------------------------------------------------------- callbacks
# Filter selections live in st.session_state.sel rather than in the checkbox
# widgets themselves: each checkbox label shows a live count, and older
# Streamlit versions forget a widget's state when its label changes.
st.session_state.setdefault("sel", {})


def is_on(key):
    return st.session_state.sel.get(key, False)


def _reset_widgets(key):
    for wk in [w for w in st.session_state if isinstance(w, str) and w.startswith(key + "#")]:
        st.session_state[wk] = False


def sync(key, widget_key):
    st.session_state.sel[key] = st.session_state[widget_key]


def facet_box(label, key, count, **kw):
    wk = f"{key}#{count}"  # new widget whenever the count changes, seeded from sel
    st.checkbox(label, value=is_on(key), key=wk, on_change=sync, args=(key, wk), **kw)


DEFAULT_SORT = "Oldest first"


def on_search():
    """Searching switches the sort to Best match; clearing the search goes back
    to the default (only if the sort is still Best match, so a sort the viewer
    picked on purpose is kept)."""
    if tokenize(st.session_state.get("q", "")):
        st.session_state.sort = "Best match"
    elif st.session_state.get("sort") == "Best match":
        st.session_state.sort = DEFAULT_SORT


def clear_all():
    for k in list(st.session_state.sel):
        st.session_state.sel[k] = False
        _reset_widgets(k)
    st.session_state.q = ""
    on_search()
    for wk in [w for w in st.session_state if isinstance(w, str) and w.startswith("facet_q_")]:
        st.session_state[wk] = ""


def unset(key):
    st.session_state.sel[key] = False
    _reset_widgets(key)


def clear_query():
    st.session_state.q = ""
    on_search()


def go(delta):
    st.session_state.page += delta


# ---------------------------------------------------------------- filtering
query = st.session_state.get("q", "")
use_notes = st.session_state.get("use_notes", True)
species_text = df["species"] if "species" in df.columns else ""
texts = (df.caption + " " + df.notes + " " + species_text) if use_notes else df.caption
scores = bm25(query, list(texts)) if tokenize(query) else pd.Series([0.0] * len(df))
search_mask = scores > 0 if tokenize(query) else pd.Series(True, index=df.index)

SEL = {f: selected(f) for f in FACETS}
MASKS = {f: VALS[f].map(lambda L, s=SEL[f]: (not s) or any(v in s for v in L)) for f in FACETS}
result = search_mask.copy()
for m in MASKS.values():
    result &= m


def counts_for(f):
    # Counts reflect every other active filter (and the search), so a number
    # next to a value is exactly what you'd get by clicking it.
    base = search_mask.copy()
    for g, m in MASKS.items():
        if g != f:
            base &= m
    return Counter(v for L in VALS[f][base] for v in L)


# ---------------------------------------------------------------- filter row
# One dropdown (popover) per facet, in a row above the search bar. Each opens
# over the page, so nothing below shifts. Long lists get their own search box
# and scroll inside a fixed-height panel.
LONG_LIST = 12  # facets with more values than this get a search box


def facet_menu(idx, f):
    c = counts_for(f)
    n_on = (sum(is_on(vkey(f, v)) for v in ALL_VALUES[f])
            + sum(is_on(pkey(f, p)) for p in HIERARCHY.get(f, {})))
    with st.popover(f"{f} · {n_on}" if n_on else f, key=f"facet_pop_{idx}"):
        if f in FACET_NOTES:
            st.caption(FACET_NOTES[f])
        n_values = len(ALL_VALUES[f])
        fq = ""
        if n_values > LONG_LIST:
            fq = (st.text_input(f"Search {f}", key=f"facet_q_{idx}", placeholder=f"Search {f.lower()}",
                                icon=":material/search:", label_visibility="collapsed",
                                live=True) or "").strip().lower()

        def keep(v, parent=None):
            return not fq or fq in v.lower() or (parent is not None and fq in parent.lower())

        groups = {p: [k for k in kids if k in ALL_VALUES[f] and keep(k, p)]
                  for p, kids in HIERARCHY.get(f, {}).items()}
        groups = {p: kids for p, kids in groups.items() if kids}
        in_groups = {k for kids in HIERARCHY.get(f, {}).values() for k in kids}
        loose = [v for v in ALL_VALUES[f] if v not in in_groups and keep(v)]

        def box(v):
            n = c.get(v, 0)
            k = vkey(f, v)
            label = species_html(v, md=True) if f == "Species" else v
            if f == "Season" and v in SEASON_ICONS:
                label = f":material/{SEASON_ICONS[v]}: {v}"   # same line icons as in the details
            facet_box(f"{label} ({n})", k, n, disabled=n == 0 and not is_on(k))

        body = st.container(height=320) if n_values > LONG_LIST else st.container()
        with body:
            if not groups and not loose:
                st.caption(f'Nothing matches "{fq}".')
            for parent, kids in groups.items():
                all_kids = [k for k in HIERARCHY[f][parent] if k in ALL_VALUES[f]]
                total = sum(c.get(k, 0) for k in all_kids)
                facet_box(f"**{parent}** ({total})", pkey(f, parent), total,
                          help=f"Select every value under {parent}")
                for k in ordered(f, kids, c):
                    _, inner = st.columns([0.08, 0.92])
                    with inner:
                        box(k)
            for v in ordered(f, loose, c):
                box(v)


def filter_row():
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown("**Filter by facet**", width="content")
        st.button("Clear all", on_click=clear_all, type="tertiary", key="clear_all_link")
    menu_facets = [f for f in FACETS if f not in FILTER_HIDE]
    with st.container(horizontal=True, gap="small"):
        for idx, f in enumerate(menu_facets):
            facet_menu(idx, f)


# ---------------------------------------------------------------- header
# Visitors switch light/dark in Streamlit's own ⋮ menu. This script tags
# <html data-myco-theme="light|dark"> from the page's real background so the
# custom colors above switch the instant the theme does (st.context.theme only
# catches up on the next rerun).
THEME_SCRIPT = """
<script>
(() => {
  if (window.__mycoTheme) return;
  window.__mycoTheme = true;
  const root = document.documentElement;
  const sync = () => {
    const app = document.querySelector('[data-testid="stApp"]') || document.body;
    const m = getComputedStyle(app).backgroundColor.match(/\\d+(\\.\\d+)?/g);
    if (!m) return;
    const [r, g, b] = m.map(Number);
    root.dataset.mycoTheme = (0.299 * r + 0.587 * g + 0.114 * b) < 128 ? 'dark' : 'light';
  };
  sync();
  setInterval(sync, 300);
})();
</script>
"""

# Same height for every photo card on the page, not just within a row. How many
# lines the pills wrap to depends on the window width and on which filters are
# on, so the tallest card is measured in the browser: clear the old minimum,
# measure, then give every card the tallest height. Runs when the page changes
# (new results, filters, page) or the window resizes.
CARD_SCRIPT = """
<script>
(() => {
  if (window.__mycoCards) return;
  window.__mycoCards = true;
  let queued = false;
  const even = () => {
    queued = false;
    const cards = [...document.querySelectorAll('[class*="st-key-card_"]')];
    if (!cards.length) return;
    cards.forEach(c => c.style.minHeight = '');
    const tallest = Math.max(...cards.map(c => c.getBoundingClientRect().height));
    cards.forEach(c => c.style.minHeight = tallest + 'px');
  };
  const later = () => { if (!queued) { queued = true; setTimeout(() => requestAnimationFrame(even), 60); } };
  new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
  window.addEventListener('resize', later);
  document.fonts && document.fonts.ready.then(later);
  later();
})();
</script>
"""

# ---------------------------------------------------------------- cursor trail
# The "forest" trail from my portfolio: pixel leaves that flutter down and
# mushrooms that pop up behind the mouse. Mouse and pen only (not touch), and
# off for anyone whose system asks for reduced motion.
TRAIL_CSS = """
<style>
.lr-trail { position: fixed; inset: 0; pointer-events: none; z-index: 2147483000; overflow: hidden; }
.lr-spark { position: absolute; left: 0; top: 0; width: 21px; height: 21px; margin: -10px 0 0 -10px;
  shape-rendering: crispEdges; --o: #1F1A17;
  filter: drop-shadow(1px 0 0 var(--o)) drop-shadow(-1px 0 0 var(--o)) drop-shadow(0 1px 0 var(--o)) drop-shadow(0 -1px 0 var(--o)); }
.lr-spark--small { width: 14px; height: 14px; margin: -7px 0 0 -7px; }
.lr-spark .f1 { animation: lr-f1 .9s steps(1) forwards; }
.lr-spark .f2 { opacity: 0; animation: lr-f2 .9s steps(1) forwards; }
.lr-spark .f3 { opacity: 0; animation: lr-f3 .9s steps(1) forwards; }
@keyframes lr-f1 { 0% { opacity: 1; } 34% { opacity: 0; } 100% { opacity: 0; } }
@keyframes lr-f2 { 0% { opacity: 0; } 34% { opacity: 1; } 67% { opacity: 0; } 100% { opacity: 0; } }
@keyframes lr-f3 { 0% { opacity: 0; } 67% { opacity: 1; } 100% { opacity: 0; } }
.lr-spark--leaf { fill: var(--t-moss); animation: lr-leaf-fall .9s steps(2) forwards; }
.lr-spark--leaf .o { fill: var(--t-sprout); }
.lr-spark--leaf.lr-spark--sprout { fill: var(--t-sprout); }
.lr-spark--leaf.lr-spark--sprout .o { fill: var(--t-moss); }
.lr-spark--mushroom { width: 24px; height: 21px; margin: -10px 0 0 -12px; fill: var(--t-persimmon);
  animation: lr-mush-pop .7s steps(1) forwards; }
.lr-spark--mushroom .o { fill: #F6F1E7; }
.lr-spark--mushroom.lr-spark--sky { fill: var(--t-sky); }
.lr-spark--mushroom.lr-spark--small { width: 16px; height: 14px; margin: -7px 0 0 -8px; }
.lr-spark--mushroom :is(.f1, .f2, .f3) { animation-duration: .7s; }
@keyframes lr-leaf-fall { 0% { translate: 0 0; } 34% { translate: 6px 10px; } 67% { translate: -4px 20px; } 100% { translate: 3px 30px; } }
@keyframes lr-mush-pop { 0% { translate: 0 0; } 34% { translate: 0 -3px; } 67% { translate: 0 0; } 100% { translate: 0 0; } }
@media (prefers-reduced-motion: reduce) { .lr-trail { display: none; } }
</style>
"""

TRAIL_SCRIPT = """
<script>
(() => {
  if (window.__mycoTrail) return;          // Streamlit reruns: start only once
  window.__mycoTrail = true;
  if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const SVGNS = "http://www.w3.org/2000/svg";
  // three frames each; "#" = main fill, "o" = second fill
  const SPRITES = {
    leaf: [
      [".....##", "...####", "..#####", ".####o.", ".##o##.", "#o.....", "#......"],
      ["##.....", "####...", "#####..", ".o####.", ".##o##.", ".....o#", "......#"],
      [".......", "....##.", "..####.", "..#o#..", ".#.....", ".......", "......."]
    ],
    mushroom: [
      ["........", "........", "........", "..####..", ".######.", "..oooo..", "..oooo.."],
      ["..####..", ".#o####.", "#####o##", "#o######", "..oooo..", "..oooo..", "..oooo.."],
      ["..####..", ".#o####.", "#####o##", "#o######", "..oooo..", "..oooo..", "..oooo.."]
    ]
  };
  const PATTERN = [["leaf", ""], ["leaf", "lr-spark--sprout"], ["mushroom", ""],
                   ["leaf", "lr-spark--sprout"], ["leaf", ""], ["mushroom", "lr-spark--sky"]];
  const SPACING = 24, MAX = 20;
  const sprite = (name) => {
    const frames = SPRITES[name];
    const svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${frames[0][0].length} ${frames[0].length}`);
    svg.setAttribute("aria-hidden", "true");
    frames.forEach((rows, i) => {
      const g = document.createElementNS(SVGNS, "g");
      g.setAttribute("class", "f" + (i + 1));
      rows.forEach((row, y) => {
        for (let x = 0; x < row.length; x++) if (row[x] !== ".") {
          const r = document.createElementNS(SVGNS, "rect");
          r.setAttribute("x", x); r.setAttribute("y", y); r.setAttribute("width", 1); r.setAttribute("height", 1);
          if (row[x] === "o") r.setAttribute("class", "o");
          g.appendChild(r);
        }
      });
      svg.appendChild(g);
    });
    return svg;
  };
  const layer = document.createElement("div");
  layer.className = "lr-trail";
  document.body.appendChild(layer);
  let last = null, count = 0;
  window.addEventListener("pointermove", (e) => {
    if (e.pointerType && e.pointerType !== "mouse" && e.pointerType !== "pen") return;
    const x = e.clientX, y = e.clientY;
    if (last && Math.abs(x - last[0]) + Math.abs(y - last[1]) < SPACING) return;
    last = [x, y];
    if (layer.childElementCount >= MAX) layer.removeChild(layer.firstChild);
    const [name, extra] = PATTERN[count % PATTERN.length];
    count++;
    const s = sprite(name);
    s.setAttribute("class", `lr-spark lr-spark--${name}${extra ? " " + extra : ""}${count % 2 ? " lr-spark--small" : ""}`);
    // snap to a 3px grid so the pixels land on whole pixels
    s.style.transform = `translate(${Math.round(x / 3) * 3}px, ${Math.round(y / 3) * 3}px)`;
    s.addEventListener("animationend", (ev) => { if (ev.target === s) s.remove(); });
    layer.appendChild(s);
  }, { passive: true });
})();
</script>
"""


# ---------------------------------------------------------------- welcome guide
@st.cache_data(show_spinner=False)
def placeholder_mushroom(size=360):
    """An anonymous mushroom for the guide's sample card (PNG bytes): a white,
    brush-painted outline on deep brown."""
    import random
    from PIL import ImageDraw
    k = 4                      # draw 4x larger, then shrink, for smooth edges
    s = size * k
    rng = random.Random(7)     # fixed seed: the same "hand" every time

    def curve(*pts, n=300):
        """Points along a Bezier through control points pts (0-1 coords). The
        inner control points are nudged a little so the line looks hand-drawn."""
        pts = [pts[0]] + [(x + rng.uniform(-.02, .02), y + rng.uniform(-.02, .02))
                          for x, y in pts[1:-1]] + [pts[-1]]
        out = []
        for t in (j / n for j in range(n + 1)):
            p = list(pts)
            while len(p) > 1:
                p = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(p, p[1:])]
            out.append((p[0][0] * s, p[0][1] * s))
        return out

    strokes = [
        curve((.21, .52), (.30, .14), (.70, .10), (.79, .50)),   # cap dome
        curve((.79, .50), (.62, .58), (.36, .56), (.21, .52)),   # cap underside
        curve((.40, .44), (.39, .70), (.38, .86), (.47, .86)),   # stem, left side and base
        curve((.47, .86), (.56, .86), (.56, .70), (.55, .55)),   # stem, right side
    ]
    import math
    w = s * .058               # full brush width
    # Each stroke is painted as a bundle of bristles. Brush pressure swells in
    # the middle and lifts at the ends, and the outer bristles run dry before
    # the stroke ends, leaving the streaky tail of a real brush. No blur: the
    # edges stay crisp, and drawing large then shrinking smooths them.
    mask = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(mask)
    for pts in strokes:
        n = len(pts) - 1
        # (offset across the brush, where along the stroke it runs dry): the
        # outer bristles give out first, so the tail breaks into streaks
        bristles = [(o + rng.uniform(-.01, .01), 1.0 - rng.uniform(0, .7) * abs(o))
                    for o in (j / 29 - .5 for j in range(30))]
        for j, (x, y) in enumerate(pts):
            t = j / n
            ax, ay = pts[min(j + 1, n)]
            bx, by = pts[max(j - 1, 0)]
            dx, dy = ax - bx, ay - by
            norm = math.hypot(dx, dy) or 1
            nx, ny = -dy / norm, dx / norm            # unit normal to the stroke
            press = .3 + .7 * math.sin(math.pi * min(max(t, .04), .96)) ** .5
            for off, dry in bristles:
                if t > dry:
                    continue
                r = w * .045 * (1.15 - .5 * abs(off))  # thicker bristles in the middle
                px, py = x + nx * off * w * press, y + ny * off * w * press
                d.ellipse([px - r, py - r, px + r, py + r], fill=255)
    im = Image.new("RGB", (s, s), "#46301F")
    im.paste(Image.new("RGB", (s, s), (248, 243, 235)), mask=mask)
    im = im.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


INAT_URL = "https://www.inaturalist.org/observations?subview=map&user_id=shehyphae&verifiable=any"
_years = sorted(y for y in df["facet: Year"] if y.isdigit()) if "Year" in FACETS else []
_timeline = f"{_years[0]}–{_years[-1]}" if _years else "—"


@dialog("How to use the browser", width="medium")
def guide():
    badges = "".join(f'<span class="b-{color}">{html.escape(f)}</span>'
                     for f, color in BADGES.items() if f in FACETS)
    photo = base64.b64encode(placeholder_mushroom()).decode()
    notes = [
        ("Photo", "click to view details"),
        ("Title", "species name, or my best guess"),
        ("Facet labels", ""),
        ("Caption", "generated by the BLIP model"),
    ]
    note_html = "".join(
        f'<div class="guide-note" style="grid-row:{n}"><span class="guide-num">{n}</span>'
        f'<span><b>{t}</b>{": " + d if d else ""}</span></div>' for n, (t, d) in enumerate(notes, 1))
    st.markdown(
        f'<div class="guide-facts"><b>Corpus:</b> {len(df)} photos taken by '
        f'<a href="https://lynn-linh.github.io/" target="_blank">@lynn-linh</a><br>'
        f'<b>Timeline:</b> {_timeline}<br>'
        f'<b>Verified observations:</b> <a href="{INAT_URL}" target="_blank">'
        f'iNaturalist @shehyphae</a></div>'
        f'<div class="guide">'
        f'<div class="mini-frame"></div>'
        f'<div class="mini-part photo" style="grid-row:1">'
        f'<img src="data:image/png;base64,{photo}" alt="Sample photo"></div>'
        f'<div class="mini-part" style="grid-row:2"><div class="card-title">Species name</div></div>'
        f'<div class="mini-part" style="grid-row:3"><div class="card-badges">{badges}</div></div>'
        f'<div class="mini-part cap" style="grid-row:4"><div class="card-cap">a mushroom growing '
        f'in the ground</div></div>'
        f'{note_html}</div>'
        f'<div class="guide-tips"><b>Filter</b> with the menus above the search bar, and '
        f'<b>search</b> to rank photos by their captions and my notes.</div>',
        unsafe_allow_html=True)
    with st.expander("Learn more"):
        st.markdown(
            "If you're interested in learning more about how to identify mushrooms, I would "
            "recommend the following books and websites, which I have referenced for the "
            "majority of these identifications.\n\n"
            "- *Mushrooms of the Redwood Coast: A Comprehensive Guide to the Fungi of Coastal "
            "Northern California*, by Christian Schwarz and Noah Siegel\n"
            "- *Mushrooms Demystified*, by David Arora\n"
            "- [MushroomExpert.com](https://www.mushroomexpert.com/)\n"
            "- [iNaturalist.org](https://www.inaturalist.org/)")
    with st.container(horizontal=True, horizontal_alignment="center"):
        if st.button("Start browsing", type="primary", key="close_guide"):
            st.rerun()


logo_html = (f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="">'
             if LOGO.exists() else "")
st.html(f'<div class="app-header">{logo_html}<h1>MycoBrowser</h1></div>{THEME_SCRIPT}{CARD_SCRIPT}{TRAIL_CSS}{TRAIL_SCRIPT}',
        unsafe_allow_javascript=True)
open_guide = st.button("How to use", icon=":material/help:", type="tertiary", key="guide_btn")
# Show the guide once when someone first opens the app, and whenever they ask.
if open_guide or not st.session_state.get("guide_seen"):
    st.session_state.guide_seen = True
    guide()

filter_row()

top = st.columns([6, 2, 1.2])
top[0].text_input("Search", key="q", placeholder='Search, e.g. "mushroom on a log" or "oysters"',
                  label_visibility="collapsed", on_change=on_search)
# Default view: oldest photos first, 48 per page. The sort lives in
# session_state["sort"] so on_search can switch it to Best match.
st.session_state.setdefault("sort", DEFAULT_SORT)
sort = top[1].selectbox("Sort", ["Best match", "Photo ID", "Newest first", "Oldest first"],
                        key="sort", label_visibility="collapsed")
per_page = top[2].selectbox("Per page", [24, 48, 96], index=1, label_visibility="collapsed")
st.toggle("Search my notes and species IDs too", key="use_notes", value=True,
          help="Off = search only the BLIP captions (what HW4's BM25 indexed).")

# active-filter chips (click to remove)
chips = [(f"{f}: {v}", vkey(f, v)) for f in FACETS for v in ALL_VALUES[f] if is_on(vkey(f, v))]
chips += [(f"{f}: {p} (all)", pkey(f, p)) for f in HIERARCHY for p in HIERARCHY[f]
          if is_on(pkey(f, p))]
if chips or tokenize(query):
    items = []
    if tokenize(query):
        items.append((f'✕ "{query}"', clear_query, (), "chip::q"))
    items += [(f"✕ {label}", unset, (k,), f"chip::{k}") for label, k in chips]
    if HAS_HORIZONTAL:
        slots = [st.container(horizontal=True)] * len(items)
    else:  # older Streamlit: lay the chips out in columns
        slots = st.columns(len(items))
    for slot, (label, cb, args, key) in zip(slots, items):
        slot.button(label, on_click=cb, args=args, key=key,
                    type="primary" if key == "chip::q" else "secondary")

ids = df.index[result]
if sort == "Best match" and tokenize(query):
    ids = sorted(ids, key=lambda i: (-scores[i], df.image[i]))
elif sort in ("Newest first", "Oldest first"):
    dated = sorted((i for i in ids if df.date[i]), key=lambda i: (df.date[i], df.image[i]),
                   reverse=sort == "Newest first")
    ids = dated + [i for i in ids if not df.date[i]]  # screenshots (no date) go last
else:
    ids = list(ids)

# go back to page 1 whenever the result set changes
sig = (tuple(k for _, k in chips), query, use_notes, sort, per_page)
if st.session_state.get("sig") != sig:
    st.session_state.sig, st.session_state.page = sig, 0
n_pages = max(1, math.ceil(len(ids) / per_page))
st.session_state.page = min(st.session_state.page, n_pages - 1)


# ---------------------------------------------------------------- detail view
def nice_date(date):
    """2022-01-04 -> 4 Jan 2022 (anything unparseable is shown as-is)."""
    try:
        d = pd.Timestamp(date[:10])
    except (ValueError, TypeError):
        return date
    if pd.isna(d):
        return date
    return f"{d.day} {d:%b} {d.year}"


def taken_html(date):
    shown = html.escape(nice_date(date))
    season = season_of(date)
    if season == "Unknown":
        return shown
    return (f'{shown}<span class="season"><span class="material-symbols-rounded msym" '
            f'aria-hidden="true">{SEASON_ICONS[season]}</span>{season}</span>')


# Hover (or tab to) the ⓘ next to these rows in the details table.
DETAIL_TIPS = {
    "Species": "My ID from the photo; sometimes a best guess.",
    "Life stage": "How developed the mushroom is: young, prime, or mature.",
    "Habitat / setting": "Where the photo was actually taken (in situ), e.g., kitchen or campus.",
    "Edibility": "For reference only. Not foraging advice.",
    "For art or science": "Captured for artistic purposes, or to document identifying features.",
    "BLIP caption": "Written automatically by the BLIP image-captioning model.",
    "Notes": "My own notes from labeling.",
}


def detail_body(i):
    r = df.loc[i]
    left, right = st.columns([3, 2])
    left.image(full(r.image), **stretch(st.image))
    rows = []

    def field(label, value_html):
        tip = DETAIL_TIPS.get(label)
        info = (f'<span class="tip" tabindex="0" role="img" aria-label="{html.escape(tip)}">'
                f'<span class="material-symbols-rounded msym" aria-hidden="true">info</span></span>'
                if tip else "")
        rows.append(f"<tr><th>{html.escape(label)}{info}</th><td>{value_html}</td></tr>")

    def facet(f):
        v = r[f"facet: {f}"] if f in FACETS else ""
        field(f, (species_html(v) if f == "Species" else html.escape(v)) if v else "—")

    facet("Species")
    if r.date:
        field("Date", taken_html(r.date))
    for f in ["Life stage", "Habitat / setting", "Edibility", "For art or science"]:
        facet(f)
    field("BLIP caption", f"<i>{highlight_html(r.caption, query)}</i>")
    if r.notes:
        field("Notes", highlight_html(r.notes, query))
    if tokenize(query):
        field("BM25 score", f"{scores[i]:.2f}")
    right.markdown(f'<div class="detail-body"><div class="detail-name">{name_html(r) or "Unidentified"}</div>'
                   f'<div class="detail-id">Photo ID: {html.escape(photo_id(r))}</div>'
                   f'<table class="detail-table">{"".join(rows)}</table></div>',
                   unsafe_allow_html=True)


def detail(i):
    """Open a photo's details. Streamlit needs a pop-up title, so it's the
    photo's name; CSS hides it visually (screen readers still get it) and the
    name shows large above the table instead, lined up with it."""
    r = df.loc[i]
    name = display_name(r)
    title = (name if r.notes else species_html(name, md=True)) if name else "Unidentified"
    dialog(title, width="large")(detail_body)(i)


# ---------------------------------------------------------------- card pills
# Always Life stage and Habitat; plus Edibility / For art or science / Season
# for any of those that has a filter ticked right now.
card_badges = {f: c for f, c in BADGES.items() if f in FACETS}
card_badges.update({f: c for f, c in ACTIVE_BADGES.items() if f in FACETS and SEL[f]})


def badge_text(f, v):
    text = html.escape(v)
    if f == "Season" and v in SEASON_ICONS:
        return f'<span class="material-symbols-rounded msym" aria-hidden="true">{SEASON_ICONS[v]}</span>{text}'
    return text


# ---------------------------------------------------------------- tabs
browse, overview = st.tabs(["Browse", "Overview of results"])

with browse:
    st.markdown(f"**{len(ids)}** of {len(df)} photos"
                + (f" · page {st.session_state.page + 1} of {n_pages}" if n_pages > 1 else ""))
    if not ids:
        st.info("Nothing matches. Remove a filter or change the search.")
    start = st.session_state.page * per_page
    page_ids = ids[start:start + per_page]
    for r0 in range(0, len(page_ids), COLS):
        cols = st.columns(COLS)
        for col, i in zip(cols, page_ids[r0:r0 + COLS]):
            r = df.loc[i]
            name = display_name(r)
            # height="stretch": every card in a row grows to the tallest one;
            # CARD_SCRIPT then evens out the rows (key -> .st-key-card_<i>)
            with col.container(border=True, height="stretch", key=f"card_{i}"):
                with st.container(key=f"photo_{i}"):
                    if st.button(f"View details: {name or 'unidentified photo'}", key=f"open_{i}"):
                        detail(i)
                    st.image(thumb(r.image), **stretch(st.image))
                badges = "".join(
                    f'<span class="b-{color}">{badge_text(f, r[f"facet: {f}"])}</span>'
                    for f, color in card_badges.items() if r[f"facet: {f}"])
                title_html = (f'<div class="card-title" title="{html.escape(name)}">{name_html(r)}</div>'
                              if name else '<div class="card-title untitled">Unidentified</div>')
                st.markdown(
                    f'<div class="card-text">'
                    f'{title_html}'
                    f'<div class="card-badges">{badges}</div>'
                    f'<div class="card-cap" title="{html.escape(r.caption)}">'
                    f'{highlight_html(r.caption, query)}</div></div>',
                    unsafe_allow_html=True)
    if n_pages > 1:
        # Previous on the left, Next pushed to the right edge of the card grid
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("← Previous", on_click=go, args=(-1,), disabled=st.session_state.page == 0)
            st.space("stretch")
            st.button("Next →", on_click=go, args=(1,), disabled=st.session_state.page >= n_pages - 1)

with overview:
    if not ids:
        st.info("No photos in the current results.")
    else:
        st.markdown(f"How the **{len(ids)}** photos in the current results break down.")
        grid = st.columns(2)
        shown = [f for f in OVERVIEW_FIRST if f in FACETS] + \
                [f for f in FACETS if f not in OVERVIEW_FIRST and f not in OVERVIEW_HIDE]
        for j, f in enumerate(shown):
            cnt = Counter(v for L in VALS[f][ids] for v in L)
            data = pd.DataFrame([(v, cnt[v]) for v in ordered(f, list(cnt), cnt)],
                                columns=["value", "photos"])
            base = alt.Chart(data).encode(
                y=alt.Y("value:N", sort=None, title=None, axis=alt.Axis(labelLimit=240)),
                x=alt.X("photos:Q", title=None),
                tooltip=["value", "photos"])
            chart = (base.mark_bar(color=PALETTE["--accent"], cornerRadiusEnd=3)
                     + base.mark_text(align="left", dx=4, color=PALETTE["--text"], font="Chivo")
                       .encode(text="photos:Q")).configure_axis(labelFont="Chivo")
            with grid[j % 2]:
                st.markdown(f"**{f}**")
                st.altair_chart(chart.properties(height=alt.Step(26)), **stretch(st.altair_chart))

        st.markdown("#### Cross-tabulate two facets")
        st.caption("A quick orthogonality check: do values of one facet predict values of the other?")
        a, b = st.columns(2)
        fa = a.selectbox("Rows", shown, index=0)
        fb = b.selectbox("Columns", shown, index=min(1, len(shown) - 1))
        long = pd.DataFrame([(x, y) for i in ids for x in VALS[fa][i] for y in VALS[fb][i]],
                            columns=[fa, fb])
        st.dataframe(pd.crosstab(long[fa], long[fb], margins=True, margins_name="Total"))

# ---------------------------------------------------------------- footer
st.markdown('<div class="site-footer">All photos © 2026 '
            '<a href="https://lynn-linh.github.io/" target="_blank">@lynn-linh</a>. '
            'All rights reserved.<br>Verified observations on '
            f'<a href="{INAT_URL}" target="_blank">iNaturalist</a>.</div>',
            unsafe_allow_html=True)
