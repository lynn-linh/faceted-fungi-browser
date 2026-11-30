"""Mushroom Photo Browser: a faceted browser with integrated search, in Streamlit.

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
    # wild habitats first, then built / indoor settings (values not listed go last)
    "Habitat / setting": ["Oak woodland", "Redwood forest", "Mixed evergreen forest", "Chaparral",
                          "Urban", "Residential", "Kitchen", "Campus", "Fungus fair", "Mixed"],
}
# Facet names as shown in the app (browser.tsv keeps the original column names).
FACET_LABELS = {"Photo purpose": "Photographic purpose", "Artistic v scientific": "For art or science"}
# Small note shown at the top of a facet's sidebar panel.
FACET_NOTES = {"Photographic purpose": "202 assignment labeling (HW 2–4)"}
# Facets listed at the bottom of the sidebar (others keep browser.tsv's order).
SIDEBAR_LAST = ["Photographic purpose"]
# Facets left out of the photo details dialog (Year repeats "Taken").
DETAIL_HIDE = {"Year", "Source"}
# Facets shown as colored badges on each card.
BADGES = {"Life stage": "green", "Habitat / setting": "blue"}
OPEN_BY_DEFAULT = 3  # how many facet panels start expanded
COLS = 4             # cards per row

st.set_page_config(page_title="Mushroom Photo Browser",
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
              "--b-blue-bg": "#E0E9F4", "--b-blue-fg": "#2D5986", "--logo-filter": "none"},
    "dark": {"--accent": "#C9894F", "--text": "#ECE4D8", "--muted": "#B0A699", "--faint": "#8E8579",
             "--b-orange-bg": "#45301E", "--b-orange-fg": "#F2B680",
             "--b-green-bg": "#2B3A26", "--b-green-fg": "#AED69F",
             "--b-blue-bg": "#24324A", "--b-blue-fg": "#AEC8EA",
             "--logo-filter": "brightness(1.9) saturate(0.8)"},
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
.card-text { margin: 0.4rem 0 0.6rem; }
.mono { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important; }
.card-title, .card-title * { font-family: 'IBM Plex Serif', Georgia, serif !important; font-style: italic;
              font-weight: 400 !important; font-size: 1rem; letter-spacing: 0; white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; line-height: 1.5; }
.card-badges { height: 3.6rem; overflow: hidden; margin: 0.3rem 0;
               display: flex; flex-wrap: wrap; align-content: flex-start; gap: 0.3rem; }
.card-badges span { font-size: 0.78rem; line-height: 1.4; padding: 0.1rem 0.5rem;
                    border-radius: 0.5rem; white-space: nowrap; }
.b-orange { background: var(--b-orange-bg); color: var(--b-orange-fg); }
.b-green  { background: var(--b-green-bg); color: var(--b-green-fg); }
.b-blue   { background: var(--b-blue-bg); color: var(--b-blue-fg); }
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
/* Intro under the page title: corpus facts plus a mini card that labels
   each part of a photo card, drawn with the cards' own styles. */
.intro { font-size: 0.9rem; color: var(--muted); line-height: 1.6; margin: 0.3rem 0 1rem; }
.intro b { color: var(--text); font-weight: 600; }
.intro a { color: inherit; }
.legend { display: inline-block; margin: 0.35rem 0 0.45rem; padding: 0.6rem 0.9rem;
          border: 1px solid color-mix(in srgb, var(--muted) 35%, transparent); border-radius: 0.6rem; }
.legend .card-title { white-space: normal; color: var(--text); }
.legend .card-badges { height: auto; margin: 0.25rem 0; }
.legend .card-cap { height: auto; display: block; }
.detail-body { padding-left: 1.1rem; }
.detail-body p { margin: 0 0 0.55rem; }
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
.detail-title, .detail-title * { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
                font-weight: 600; font-size: 1.45rem; margin: 0 0 0.6rem; line-height: 1.3; }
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


def clear_all():
    for k in list(st.session_state.sel):
        st.session_state.sel[k] = False
        _reset_widgets(k)
    st.session_state.q = ""


def unset(key):
    st.session_state.sel[key] = False
    _reset_widgets(key)


def clear_query():
    st.session_state.q = ""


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


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### Filter by facet")
    st.button("Clear all", on_click=clear_all, **stretch(st.button))
    sidebar_facets = ([f for f in FACETS if f not in SIDEBAR_LAST]
                      + [f for f in SIDEBAR_LAST if f in FACETS])
    for idx, f in enumerate(sidebar_facets):
        c = counts_for(f)
        with st.expander(f, expanded=idx < OPEN_BY_DEFAULT):
            if f in FACET_NOTES:
                st.caption(FACET_NOTES[f])

            def box(v, f=f, c=c):
                n = c.get(v, 0)
                k = vkey(f, v)
                label = species_html(v, md=True) if f == "Species" else v
                facet_box(f"{label} ({n})", k, n, disabled=n == 0 and not is_on(k))

            grouped = set()
            for parent, kids in HIERARCHY.get(f, {}).items():
                kids = [k for k in kids if k in ALL_VALUES[f]]
                if not kids:
                    continue
                grouped |= set(kids)
                total = sum(c.get(k, 0) for k in kids)
                facet_box(f"**{parent}** ({total})", pkey(f, parent), total,
                            help=f"Select every value under {parent}")
                for k in ordered(f, kids, c):
                    _, inner = st.columns([0.08, 0.92])
                    with inner:
                        box(k)
            for v in ordered(f, [v for v in ALL_VALUES[f] if v not in grouped], c):
                box(v)
    st.divider()
    st.toggle("Search my notes and species IDs too", key="use_notes", value=True,
              help="Off = search only the BLIP captions (what HW4's BM25 indexed).")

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
logo_html = (f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="">'
             if LOGO.exists() else "")
st.html(f'<div class="app-header">{logo_html}<h1>Mushroom Photo Browser</h1></div>{THEME_SCRIPT}',
        unsafe_allow_javascript=True)
_years = sorted(y for y in df["facet: Year"] if y.isdigit()) if "Year" in FACETS else []
_timeline = f"{_years[0]}–{_years[-1]}" if _years else "—"
_legend_badges = "".join(f'<span class="b-{color}">{html.escape(f)}</span>'
                         for f, color in BADGES.items() if f in FACETS)
st.markdown(
    f'<div class="intro">'
    f'<div><b>Corpus:</b> {len(df)} photos taken by '
    f'<a href="https://lynn-linh.github.io/" target="_blank">@lynn-linh</a></div>'
    f'<div><b>Timeline:</b> {_timeline}</div>'
    f'<div><b>How to read each photo card:</b></div>'
    f'<div class="legend">'
    f'<div class="card-title">Species name or best guess</div>'
    f'<div class="card-badges">{_legend_badges}</div>'
    f'<div class="card-cap">Caption written automatically by BLIP, an AI image-captioning model</div>'
    f'</div>'
    f'<div>Click a photo for full details.</div>'
    f'</div>', unsafe_allow_html=True)

top = st.columns([6, 2, 1.2])
top[0].text_input("Search", key="q", placeholder='Search, e.g. "mushroom on a log" or "oysters"',
                  label_visibility="collapsed")
sort = top[1].selectbox("Sort", ["Best match", "Photo ID", "Newest first", "Oldest first"],
                        label_visibility="collapsed")
per_page = top[2].selectbox("Per page", [24, 48, 96], label_visibility="collapsed")

# active-filter chips (click to remove)
chips = [(f"{f}: {v}", vkey(f, v)) for f in FACETS for v in ALL_VALUES[f] if is_on(vkey(f, v))]
chips += [(f"{f}: {p} (all)", pkey(f, p)) for f in HIERARCHY for p in HIERARCHY[f]
          if is_on(pkey(f, p))]
if chips or tokenize(query):
    items = []
    if tokenize(query):
        items.append((f'✕ "{query}"', clear_query, (), "chip::q"))
    items += [(f"✕ {label}", unset, (k,), f"chip::{k}") for label, k in chips]
    items.append(("Clear all", clear_all, (), "chip::all"))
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
@dialog("Photo details", width="large")
def detail(i):
    r = df.loc[i]
    left, right = st.columns([3, 2])
    left.image(full(r.image), **stretch(st.image))
    with right:
        st.markdown(f'<div class="detail-title">{name_html(r) or "Unidentified"}</div>',
                    unsafe_allow_html=True)
        body = [f'<div class="detail-id">Photo ID: {html.escape(photo_id(r))}</div>']

        def field(label, value_html):
            body.append(f"<p><b>{html.escape(label)}:</b> {value_html}</p>")

        for f in FACETS:
            if f in DETAIL_HIDE:
                continue
            v = r[f"facet: {f}"]
            field(f, (species_html(v) if f == "Species" else html.escape(v)) if v else "—")
        if r.date:
            field("Taken", html.escape(r.date))
        field("BLIP caption", f"<i>{highlight_html(r.caption, query)}</i>")
        if r.notes:
            field("My notes", highlight_html(r.notes, query))
        if tokenize(query):
            field("BM25 score", f"{scores[i]:.2f}")
        st.markdown(f'<div class="detail-body">{"".join(body)}</div>', unsafe_allow_html=True)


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
            with col.container(border=True):
                with st.container(key=f"photo_{i}"):
                    if st.button(f"View details: {name or 'unidentified photo'}", key=f"open_{i}"):
                        detail(i)
                    st.image(thumb(r.image), **stretch(st.image))
                badges = "".join(
                    f'<span class="b-{color}">{html.escape(r[f"facet: {f}"])}</span>'
                    for f, color in BADGES.items() if f in FACETS and r[f"facet: {f}"])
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
        nav = st.columns([1, 1, 6])
        nav[0].button("← Previous", on_click=go, args=(-1,), disabled=st.session_state.page == 0)
        nav[1].button("Next →", on_click=go, args=(1,), disabled=st.session_state.page >= n_pages - 1)

with overview:
    if not ids:
        st.info("No photos in the current results.")
    else:
        st.markdown(f"How the **{len(ids)}** photos in the current results break down.")
        grid = st.columns(2)
        for j, f in enumerate(FACETS):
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
        fa = a.selectbox("Rows", FACETS, index=0)
        fb = b.selectbox("Columns", FACETS, index=min(1, len(FACETS) - 1))
        long = pd.DataFrame([(x, y) for i in ids for x in VALS[fa][i] for y in VALS[fb][i]],
                            columns=[fa, fb])
        st.dataframe(pd.crosstab(long[fa], long[fb], margins=True, margins_name="Total"))
