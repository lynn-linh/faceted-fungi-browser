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
    "artistic v scientific": "Artistic v scientific",
}

# Optional parent groupings for the Habitat / setting facet (edit freely).
HABITAT_GROUPS = {
    "Wildland": ["Oak woodland", "Redwood forest", "Mixed evergreen forest", "Chaparral"],
    "Built environment": ["Urban", "Residential", "Campus"],
    "Indoors (after harvest)": ["Kitchen", "Fungus fair"],
}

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

out_cols = ["image", "title"] + [f"facet: {v}" for v in FACETS.values()] + ["facet: Year", "facet: Source", "date", "caption", "notes"]
out = []
for r in labels:
    img = r["image_file"]
    assert img in images, f"missing image {img}"
    notes = clean(r.get("notes"))
    cap = caps.get(img, "")
    row = {"image": img,
           "title": f"{r['photo_id']}" + (f" · {notes}" if notes else ""),
           "caption": cap, "notes": notes}
    for col, label in FACETS.items():
        row[f"facet: {label}"] = clean(r.get(col))
    date = str(r.get("capture_date") or "")[:10]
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

print(f"wrote {len(out)} rows to browser/browser.tsv")
for label in list(FACETS.values()) + ["Year", "Source"]:
    vals = sorted({row[f'facet: {label}'] for row in out})
    print(f"  {label}: {vals}")
ungrouped = present - {k for ks in HABITAT_GROUPS.values() for k in ks}
if ungrouped: print("  habitat values left top-level:", sorted(ungrouped))
