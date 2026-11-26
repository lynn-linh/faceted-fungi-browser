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
    "Photo purpose": ["Placing the mushroom", "Examining the specimen", "Watching change over time"],
    "Life stage": ["Young", "Prime", "Mature"],
    "Artistic v scientific": ["Artistic", "Scientific"],
}
# Facets shown as colored badges on each card.
BADGES = {"Photo purpose": "orange", "Life stage": "green", "Habitat / setting": "blue"}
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

# Card layout: every card is the same height. The title is one line, badges
# get a fixed two-row box, and the caption is clamped to two lines (hover a
# card's text to see the full caption).
st.markdown("""
<style>
.card-text { margin: 0.4rem 0 0.6rem; }
.mono { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important; }
.card-title, .card-title * { font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
              font-weight: 500; font-size: 0.95rem; letter-spacing: -0.01em; white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; line-height: 1.5; }
.card-badges { height: 3.6rem; overflow: hidden; margin: 0.3rem 0;
               display: flex; flex-wrap: wrap; align-content: flex-start; gap: 0.3rem; }
.card-badges span { font-size: 0.78rem; line-height: 1.4; padding: 0.1rem 0.5rem;
                    border-radius: 0.5rem; white-space: nowrap; }
.b-orange { background: #FBE6D4; color: #A4501A; }
.b-green  { background: #E2EFDC; color: #3B6B2E; }
.b-blue   { background: #E0E9F4; color: #2D5986; }
.card-cap { font-size: 0.875rem; color: #7A736A; line-height: 1.4;
            height: 2.8em; overflow: hidden; display: -webkit-box;
            -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.app-header { display: flex; align-items: center; gap: 1rem; margin-bottom: 0.2rem; }
.app-header img { height: 84px; }
.app-header h1, .app-header h1 * { margin: 0; padding: 0; font-family: 'IBM Plex Mono', ui-monospace, Menlo, monospace !important;
                 font-weight: 600; letter-spacing: -0.02em; }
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
texts = (df.caption + " " + df.notes) if use_notes else df.caption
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
    st.caption("Pick one or more values in a facet. Photos must match every facet you use.")
    st.button("Clear all", on_click=clear_all, **stretch(st.button))
    for idx, f in enumerate(FACETS):
        c = counts_for(f)
        with st.expander(f, expanded=idx < OPEN_BY_DEFAULT):
            def box(v, f=f, c=c):
                n = c.get(v, 0)
                k = vkey(f, v)
                facet_box(f"{v} ({n})", k, n, disabled=n == 0 and not is_on(k))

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
    st.toggle("Search my species notes too", key="use_notes", value=True,
              help="Off = search only the BLIP captions (what HW4's BM25 indexed).")

# ---------------------------------------------------------------- header
if LOGO.exists():
    logo_b64 = base64.b64encode(LOGO.read_bytes()).decode()
    st.markdown(f'<div class="app-header"><img src="data:image/png;base64,{logo_b64}" alt="">'
                f'<h1>Mushroom Photo Browser</h1></div>', unsafe_allow_html=True)
else:
    st.title("Mushroom Photo Browser")
st.caption(f"{len(df)} of my own fungi photos · {len(FACETS)} facets · "
           "search ranks with BM25 over BLIP captions (and my notes)")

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
        st.markdown(f'<div class="detail-title">{html.escape(r.title)}</div>', unsafe_allow_html=True)
        for f in FACETS:
            st.markdown(f"**{f}:** {r[f'facet: {f}'] or '—'}")
        if r.date:
            st.markdown(f"**Taken:** {r.date}")
        st.markdown(f"**BLIP caption:** _{highlight(r.caption, query)}_")
        if r.notes:
            st.markdown(f"**My notes:** {highlight(r.notes, query)}")
        if tokenize(query):
            st.markdown(f"**BM25 score:** {scores[i]:.2f}")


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
            with col.container(border=True):
                st.image(thumb(r.image), **stretch(st.image))
                badges = "".join(
                    f'<span class="b-{color}">{html.escape(r[f"facet: {f}"])}</span>'
                    for f, color in BADGES.items() if f in FACETS and r[f"facet: {f}"])
                st.markdown(
                    f'<div class="card-text">'
                    f'<div class="card-title" title="{html.escape(r.title)}">{html.escape(r.title)}</div>'
                    f'<div class="card-badges">{badges}</div>'
                    f'<div class="card-cap" title="{html.escape(r.caption)}">'
                    f'{highlight_html(r.caption, query)}</div></div>',
                    unsafe_allow_html=True)
                if st.button("Details", key=f"d::{r.image}", **stretch(st.button)):
                    detail(i)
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
            chart = (base.mark_bar(color="#8B5A2B", cornerRadiusEnd=3)
                     + base.mark_text(align="left", dx=4, color="#2E2A24", font="Chivo")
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
