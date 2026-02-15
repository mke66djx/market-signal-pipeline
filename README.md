# Sacramento County Flip & Heatmap Pipeline

This project detects **quick property resales ("flips")** from a transfer list, attaches latitude/longitude either from a **local geocode cache** or the **Google Maps Geocoding API**, and produces an **interactive Folium heatmap** (with multiple layers).

## Folder layout

```
SacCountyData/
  master_pipeline.py
  sac_pipeline/
    detect_flips.py
    rebuild_geocoded_from_cache.py
    geocode_api.py
    heatmap_layers.py
  data/
    cache/geocode_cache.csv
    reference/...
  notebooks/...
  outputs/   # generated
```

## Quick start (Colab)

```bash
%cd /content/drive/MyDrive/SacCountyData
!python master_pipeline.py \
  --base_dir . \
  --transfers_csv "two_year_transfers_WITH_all_merged_data.csv" \
  --months_window 18 \
  --min_abs_delta 10000 \
  --min_pct_delta 0.05 \
  --geocode_mode cache
```

Where `two_year_transfers_WITH_all_merged_data.csv` can live in any of:
- `data/`, `data/inputs/`, `data/processed/`
- `outputs/` (backward compatible)
- an absolute path

### Outputs
- `outputs/standard_flip_heatmap.html`
- `outputs/developer_flip_heatmap.html`
- plus the intermediate CSVs (`flips_geocode_ready_18m.csv`, `standard_geocoded_18m_nomp.csv`, etc.)

## Notes
- The **geocode cache** is stored at `data/cache/geocode_cache.csv`.
- `outputs/` is meant to be disposable (re-generated each run).
