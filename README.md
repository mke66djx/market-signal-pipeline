# Market Signal Engine

Multi-county real estate analytics pipeline that turns county deed/parcel transfer data into **market signals**, **maps**, and **charts** for recurring reporting and publishing (e.g., posting to X).

> Current focus: flip detection + heatmap generation (Sacramento County).  
> Designed to expand: additional counties, additional metrics beyond flips, scheduled chart/map generation.

---

## What it does

**Ingest → Detect → Geocode → Visualize**

- Detects property “events” from transfer history (currently: flips, incl. standard vs developer/new-build)
- Geocodes properties via:
  - **cache mode** (no API calls), or
  - **API mode** (optional Google Maps Geocoding API)
- Produces interactive **HTML heatmaps** and intermediate CSV outputs

---

## Project layout

```
.
├── master_pipeline.py          # main entrypoint
├── sac_pipeline/               # core pipeline modules (scripts)
├── data/
│   ├── inputs/                 # put raw/merged transfer inputs here (NOT tracked)
│   ├── cache/                  # geocode_cache.csv lives here (NOT tracked)
│   └── reference/              # optional reference inputs (tracked if non-sensitive)
├── outputs/                    # generated outputs (NOT tracked)
├── notebooks/                  # exploratory notebooks
└── requirements.txt
```

---

## Inputs

### Required
Place your transfer dataset here:

- `data/inputs/two_year_transfers_WITH_all_merged_data.csv`

The pipeline expects key columns such as parcel identifier + sale date + sale price.  
(For Sacramento County data, these often include `PARCEL_NUMBER`, `TR_EVENT_DT`, `TR_STAMP_CONV`, and situs address fields.)

### Optional: geocode cache (recommended)
For cache-based geocoding:

- `data/cache/geocode_cache.csv`

---

## Quickstart (local)

```bash
pip install -r requirements.txt

python master_pipeline.py   --base_dir .   --transfers_csv two_year_transfers_WITH_all_merged_data.csv   --months_window 18   --min_abs_delta 10000   --min_pct_delta 0.05   --geocode_mode cache
```

Outputs will be written to `./outputs/`.



### Heatmap address overlay (new)
By default, the heatmap will add an **Addresses** overlay that automatically appears when you zoom in (default threshold: zoom ≥ 16).

Useful flags:
- `--show_addresses y|n` (default `y`)
- `--address_zoom 16` (show overlay only when zoomed in)
- `--address_col ADDRESS_STRING` (choose which column to display)
- `--address_labels y|n` (default `n`; set `y` to show always-visible labels — can be cluttered)
- `--address_max_points 5000` (cap address points)

Example:
```bash
python master_pipeline.py --base_dir . --geocode_mode cache --show_addresses y --address_zoom 16 --address_labels n
```

---

## Quickstart (Google Colab)

1) Mount Drive and `cd` into the repo folder:
```bash
from google.colab import drive
drive.mount('/content/drive')

%cd /content/drive/MyDrive/SacCountyData_clean
```

2) Install deps:
```bash
!pip -q install -r requirements.txt
```

3) Run:
```bash
!python master_pipeline.py   --base_dir .   --transfers_csv two_year_transfers_WITH_all_merged_data.csv   --months_window 18   --min_abs_delta 10000   --min_pct_delta 0.05   --geocode_mode cache
```

4) View the output HTML in Colab:
```python
from IPython.display import IFrame

IFrame("outputs/standard_flip_heatmap.html", width=1100, height=650)
IFrame("outputs/developer_flip_heatmap.html", width=1100, height=650)
```

---

## Geocoding modes

### Cache mode (`--geocode_mode cache`)
- **No external API calls**
- Looks up lat/lon from `data/cache/geocode_cache.csv`
- Best for repeat runs / reproducibility

### API mode (`--geocode_mode api`)
- Uses Google Maps Geocoding API (optional)
- Provide an API key via environment variable:
```bash
export GOOGLE_MAPS_API_KEY="YOUR_KEY"
```

---

## Outputs

Typical outputs include:

- `outputs/standard_flip_heatmap.html`
- `outputs/developer_flip_heatmap.html`

Intermediate artifacts (useful for debugging / analysis):

- `outputs/flips_detected_18m.csv`
- `outputs/flips_geocode_ready_18m.csv`
- `outputs/developer_detected_18m.csv`
- `outputs/developer_geocode_ready_18m.csv`
- `outputs/standard_geocoded_18m_nomp.csv`
- `outputs/developer_geocoded_18m_nomp.csv`

---

## Extending to other counties / metrics (roadmap)

Planned improvements:
- County “adapters” (standardize column mapping + address normalization per county)
- More event types (price cuts, distressed sales, investor activity, volume spikes)
- Time-series charts and automated scheduled generation
- Optional automated publishing workflow (e.g., post charts/maps to X)

---

## Data & privacy

This project may involve address-level and transaction-level data.

**Do not commit**:
- raw transfer CSVs
- geocode caches (may include addresses)
- generated outputs containing sensitive points

Use `.gitignore` to keep `data/inputs/`, `data/cache/`, and `outputs/` out of version control. Consider creating synthetic or aggregated sample datasets if you plan to make the repo public.

---

## License

Choose a license when you’re ready (MIT is common for open-source; private repos can omit).
