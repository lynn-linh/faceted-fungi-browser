"""Build browser.tsv and tags_hierarchy.tsv for the faceted browser.

Run from the Final Project folder:  python3 browser/build_browser.py
Re-run any time hand_labels.xlsx changes. Later, model predictions and
clusters can be added as extra `facet:` columns (see EXTRA_FACETS).
"""
import csv, os
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # Final Project/

# spreadsheet column -> facet label shown in the sidebar
FACETS = {
    "photo purpose": "Photo purpose",
    "habitat/setting": "Habitat / setting",
    "edibility": "Edibility",
    "life stage": "Life stage",
    "art v science": "Artistic v scientific",  # shown in the app as "For art or science"
}

# Species identifications (from HW2). Photos without one get this value, so
# the facet shows how much of the collection is identified at all.
SPECIES_COL = "species"
UNIDENTIFIED = "Not identified"

# Optional parent groupings for the Habitat / setting facet. Left empty so the
# sidebar shows the habitat values as one flat list, as labeled. To group them,
# add e.g. "Wildland": ["Oak woodland", "Redwood forest"].
HABITAT_GROUPS = {}

def tidy_species(v):
    """Genus capitalized, species epithet lowercase: "hypholoma Fasciculare" ->
    "Hypholoma fasciculare". A word after "on"/"and" is another genus, so it's
    capitalized too ("Hypomyces microspermus on Xerocomellus"). A bare "?" or
    "??" means not identified."""
    words = " ".join(str(v or "").split()).split()
    if not words or all(set(w) <= {"?"} for w in words):
        return ""
    out = []
    for j, w in enumerate(words):
        genus = j == 0 or words[j - 1].lower() in {"on", "and"}
        if w.lower() in {"on", "and"} or not genus:
            out.append(w.lower())
        else:
            out.append(w[:1].upper() + w[1:].lower())
    return " ".join(out)

def clean(v):
    v = "" if v is None else str(v).strip()
    return v[:1].upper() + v[1:] if v else ""

# hand labels
ws = openpyxl.load_workbook(os.path.join(ROOT, "hand_labels.xlsx"), data_only=True).active
rows = list(ws.iter_rows(values_only=True))
hdr = [str(h).strip().lower() if h else "" for h in rows[0]]
labels = [dict(zip(hdr, r)) for r in rows[1:] if r[0]]

# captions + source type
caps = {r["filename"]: r["text"] for r in csv.DictReader(open(os.path.join(ROOT, "captions_final.tsv")), delimiter="\t")}
items = {r["photo_id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "items.csv")))}
images = set(os.listdir(os.path.join(ROOT, "images")))

out_cols = (["image", "title"] + [f"facet: {v}" for v in FACETS.values()]
            + ["facet: Species", "facet: Year", "facet: Source", "date", "caption", "notes", "species"])
out, skipped = [], []
for r in labels:
    img = r["image_file"]
    if img not in images:   # photo removed from images/ (or a filename typo): leave it out
        skipped.append(f"{r['photo_id']} ({img})")
        continue
    notes = clean(r.get("notes"))
    cap = caps.get(img, "")
    row = {"image": img,
           "title": f"{r['photo_id']}" + (f" · {notes}" if notes else ""),
           "caption": cap, "notes": notes}
    for col, label in FACETS.items():
        row[f"facet: {label}"] = clean(r.get(col))
    date = str(r.get("capture_date") or "")[:10]
    species = tidy_species(r.get(SPECIES_COL))
    row["species"] = species
    row["facet: Species"] = species or UNIDENTIFIED
    row["date"] = date
    row["facet: Year"] = date[:4] if date[:4].isdigit() else "Unknown"
    row["facet: Source"] = clean(items[r["photo_id"]]["source_type"])
    out.append(row)

with open(os.path.join(HERE, "browser.tsv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=out_cols, delimiter="\t"); w.writeheader(); w.writerows(out)

present = {row["facet: Habitat / setting"] for row in out}
with open(os.path.join(HERE, "tags_hierarchy.tsv"), "w") as f:
    for parent, kids in HABITAT_GROUPS.items():
        for k in kids:
            if k in present:
                f.write(f"Habitat / setting: {parent} > {k}\n")

    # Group species under their genus (first word) when the genus has 2+ names,
    # e.g. "Mycena > Mycena acicula" and "Mycena > Mycena sp.".
    by_genus = {}
    for sp in sorted({row["species"] for row in out if row["species"]}):
        by_genus.setdefault(sp.split()[0], []).append(sp)
    for genus, names in by_genus.items():
        if len(names) < 2:  # a genus with one name stays flat
            continue
        for sp in names:
            f.write(f"Species: {genus} > {sp}\n")

print(f"wrote {len(out)} rows to browser/browser.tsv")
if skipped:
    print(f"  SKIPPED {len(skipped)} row(s) with no file in images/:", ", ".join(skipped))
for label in list(FACETS.values()) + ["Species", "Year", "Source"]:
    vals = sorted({row[f'facet: {label}'] for row in out})
    print(f"  {label}: {vals}")
ungrouped = present - {k for ks in HABITAT_GROUPS.values() for k in ks}
if HABITAT_GROUPS and ungrouped: print("  habitat values left top-level:", sorted(ungrouped))
