# Mushroom Photo Browser

A faceted browser with integrated search over 326 mushroom photos, built in Streamlit
for INFO 202 (Information Organization & Retrieval).

## Run locally

From this folder:

```bash
pip install -r browser/requirements.txt
streamlit run browser/app.py
```

## Layout

- `browser/app.py`: the Streamlit app
- `browser/browser.tsv`, `browser/tags_hierarchy.tsv`: facet data (written by `browser/build_browser.py`)
- `browser/assets/`: logo, favicon and fonts (IBM Plex Mono and Chivo, SIL Open Font License)
- `images/`: the photos
- `.streamlit/config.toml`: theme

## Deploy

Hosted on Streamlit Community Cloud from this repo, with `browser/app.py` as the main file.
