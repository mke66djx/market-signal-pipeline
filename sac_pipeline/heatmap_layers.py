# -*- coding: utf-8 -*-
import argparse, os, math, re
from typing import Tuple
import numpy as np
import pandas as pd
import folium
from folium.plugins import HeatMap, MarkerCluster

def log(msg): print(f"[{pd.Timestamp.now().strftime('%H:%M:%S')}] {msg}")

def to_float(s): 
    return pd.to_numeric(pd.Series(s).astype(str).str.replace(",",""), errors="coerce")

def normalize_pct(s: pd.Series) -> pd.Series:
    x = to_float(s)
    vals = x.replace([np.inf, -np.inf], np.nan).dropna()
    if not vals.empty and vals.median() > 1:
        x = x / 100.0
    return x.clip(0,1).fillna(0.0)

def normalize_abs_log(s: pd.Series) -> pd.Series:
    x = to_float(s).clip(lower=0)
    if x.dropna().empty: return x.fillna(0.0)
    p95 = np.nanpercentile(x.dropna(), 95)
    # log1p scaling reduces extreme dominance
    denom = np.log1p(p95 if p95>0 else (x.max() if x.max()>0 else 1.0))
    return (np.log1p(x) / denom).clip(0,1).fillna(0.0)

def inv_months(months: pd.Series, cap=18.0) -> pd.Series:
    m = to_float(months).fillna(cap).clip(lower=0, upper=cap)
    return ((cap - m)/cap).clip(0,1).fillna(0.0)

DEV_PAT = re.compile(r"\b(LLC|INC|HOMES?|BUILD(ER|ING|ERS)|DEVELOP(MENT)?|CONSTRUCTION|L(P|LLP)|COMPANY|CORP)\b", re.I)

def year_of(date_str) -> float:
    try:
        dt = pd.to_datetime(str(date_str), errors="coerce")
        return float(dt.year) if pd.notna(dt) else np.nan
    except Exception:
        return np.nan

def flag_newbuild(df: pd.DataFrame) -> pd.Series:
    # 1. Capture Sale and Build Years
    y2 = df.get("SECOND_SALE_DATE", "").map(year_of)
    yeff = to_float(df.get("EFFECTIVE_YEAR"))
    ybuilt = to_float(df.get("YEAR_BUILT"))
    
    # Flag if build year or effective year matches the sale window (New Construction)
    cond_yrbuilt = (~ybuilt.isna()) & (~y2.isna()) & (abs(ybuilt - y2) <= 1)
    cond_yeff    = (~yeff.isna()) & (~y2.isna()) & (abs(yeff - y2) <= 1)

    # 2. Improvement Ratio Check (The "Developer Trap")
    # Verified column names: LAND and IM (captured as LAND_VALUE and IMPROVEMENT_VALUE)
    land_val = to_float(df.get("LAND_VALUE"))
    imp_val  = to_float(df.get("IMPROVEMENT_VALUE"))
    
    # If the house structure (IM) is worth less than 10% of the total land value,
    # it was likely a vacant lot or a tear-down when the developer bought it.
    # True flips usually have a significant existing structure.
    cond_raw_land = (imp_val / (land_val + 1)) < 0.10

    # 3. Extreme Profit Delta
    # Renovation flips rarely hit 300% profit; lot-to-home conversions often do.
    delta_pct = to_float(df.get("DELTA_PCT"))
    cond_extreme_delta = (delta_pct > 3.0)

    # 4. Developer Names (Existing regex)
    cond_devparty = pd.Series(False, index=df.index)
    for col in ("TR_GRANTOR","TR_GRANTEE"):
        if col in df.columns:
            cond_devparty |= df[col].astype(str).str.contains(DEV_PAT, na=False)

    # Return True for any row that should be BLOCKED from the heatmap
    return cond_yrbuilt | cond_yeff | cond_raw_land | cond_extreme_delta | cond_devparty

def build_points(df: pd.DataFrame, weights: pd.Series):
    pts = []
    for (_, r), w in zip(df.iterrows(), weights):
        try:
            lat = float(r["lat"]); lon = float(r["lon"])
            if math.isnan(lat) or math.isnan(lon): continue
        except Exception:
            continue
        if w is None or (isinstance(w, float) and math.isnan(w)): w = 1.0
        pts.append([lat, lon, float(w)])
    return pts

def add_layer(m, df, weights, name, show=False, radius=18, blur=22, min_opacity=0.2):
    fg = folium.FeatureGroup(name=name, show=show)
    pts = build_points(df, weights)
    if pts:
        HeatMap(pts, radius=radius, blur=blur, min_opacity=min_opacity, max_zoom=18).add_to(fg)
        fg.add_to(m)
        log(f"  - {name}: {len(pts):,} points")
    else:
        log(f"  - {name}: no points (skipped)")


def add_address_layer(m, df, address_col="ADDRESS_STRING", zoom_threshold=16, labels="n", max_points=5000):
    """Overlay address points that appear only when zoomed in.
    - labels=y: show addresses as permanent labels (can be cluttered).
    - labels=n: show addresses on hover (clustered).
    """
    labels_on = str(labels).lower().startswith("y")

    # Build address text with fallback
    if address_col in df.columns:
        addr = df[address_col].astype(str)
    else:
        # Best-effort fallback
        parts = []
        if "SITUS" in df.columns:
            parts.append(df["SITUS"].astype(str))
        if "SITUS_CITY" in df.columns:
            parts.append(df["SITUS_CITY"].astype(str))
        if "SITUS_ZIP" in df.columns:
            parts.append(df["SITUS_ZIP"].astype(str))
        if parts:
            addr = parts[0]
            for p in parts[1:]:
                addr = addr + (", " if p.name == "SITUS_CITY" else " ") + p
        else:
            addr = pd.Series("", index=df.index)

    work = df.copy()
    work["_ADDR_LABEL"] = addr.fillna("").replace("nan", "").str.strip()
    work = work[work["_ADDR_LABEL"].astype(str).str.len() > 0].copy()

    # If huge, keep the most "important" points (by absolute delta if available)
    if len(work) > int(max_points):
        if "DELTA_ABS" in work.columns:
            work["_DELTA_ABS_NUM"] = to_float(work["DELTA_ABS"])
            work = work.sort_values("_DELTA_ABS_NUM", ascending=False).head(int(max_points)).copy()
        else:
            work = work.sample(int(max_points), random_state=7).copy()

    fg = folium.FeatureGroup(name=f"Addresses (zoom≥{int(zoom_threshold)})", show=False)

    if labels_on:
        # No clustering (permanent labels don't play well with clusters)
        for _, row in work.iterrows():
            try:
                lat = float(row["lat"]); lon = float(row["lon"])
                if math.isnan(lat) or math.isnan(lon): 
                    continue
            except Exception:
                continue
            tip = folium.Tooltip(str(row["_ADDR_LABEL"]), permanent=True, sticky=False, direction="top", opacity=0.9)
            folium.CircleMarker(
                location=(lat, lon),
                radius=3,
                weight=0,
                fill=True,
                fill_opacity=0.85,
                tooltip=tip,
            ).add_to(fg)
    else:
        # Clustered hover tooltips (cleaner at scale)
        cluster = MarkerCluster(name="Address points").add_to(fg)
        for _, row in work.iterrows():
            try:
                lat = float(row["lat"]); lon = float(row["lon"])
                if math.isnan(lat) or math.isnan(lon): 
                    continue
            except Exception:
                continue
            folium.CircleMarker(
                location=(lat, lon),
                radius=3,
                weight=0,
                fill=True,
                fill_opacity=0.75,
                tooltip=str(row["_ADDR_LABEL"]),
                popup=str(row["_ADDR_LABEL"]),
            ).add_to(cluster)

    fg.add_to(m)

    # Auto-toggle by zoom
    map_var = m.get_name()
    layer_var = fg.get_name()
    js = f"""
    <script>
    (function() {{
      var map = {map_var};
      var layer = {layer_var};
      var Z = {int(zoom_threshold)};
      function sync() {{
        var z = map.getZoom();
        if (z >= Z) {{
          if (!map.hasLayer(layer)) map.addLayer(layer);
        }} else {{
          if (map.hasLayer(layer)) map.removeLayer(layer);
        }}
      }}
      map.whenReady(sync);
      map.on('zoomend', sync);
    }})();
    </script>
    """
    m.get_root().html.add_child(folium.Element(js))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_dir", required=True)
    ap.add_argument("--infile", default="flips_geocoded_18m.csv")
    ap.add_argument("--show_addresses", default="y", help="y/n — show address points when zoomed in (default y)")
    ap.add_argument("--address_zoom", type=int, default=16, help="Zoom level at which to show addresses (default 16)")
    ap.add_argument("--address_col", default="ADDRESS_STRING", help="Column to use for address label (default ADDRESS_STRING)")
    ap.add_argument("--address_labels", default="n", help="y/n — show addresses as always-visible labels (default n; hover tooltips instead)")
    ap.add_argument("--address_max_points", type=int, default=5000, help="Cap address points to this many (default 5000)")
    ap.add_argument("--exclude_newbuild", default="y", help="y/n — drop likely new construction (default y)")
    ap.add_argument("--drop_multi_parcel", default="y", help="y/n — drop TR_MULTI_PARCEL==1 if present (default y)")
    ap.add_argument("--center_lat", type=float, default=38.58)
    ap.add_argument("--center_lon", type=float, default=-121.49)
    ap.add_argument("--zoom", type=int, default=11)
    args = ap.parse_args()

    base = args.base_dir
    out_dir = os.path.join(base, "outputs"); os.makedirs(out_dir, exist_ok=True)
    infile = args.infile if os.path.isabs(args.infile) else os.path.join(out_dir, args.infile)
    if not os.path.isfile(infile): raise FileNotFoundError(infile)
    log(f"Loading {infile}")
    df = pd.read_csv(infile, dtype=str, encoding="utf-8-sig")

    # Clean coords
    for c in ("lat","lon"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    df = df[df["lat"].between(-90, 90) & df["lon"].between(-180, 180)].copy()

    total0 = len(df)

    # Optional: drop multi-parcel rows
    if args.drop_multi_parcel.lower().startswith("y") and "TR_MULTI_PARCEL" in df.columns:
        before = len(df)
        df = df[~df["TR_MULTI_PARCEL"].astype(str).str.strip().isin(["1","Y","T","TRUE","True"])].copy()
        log(f"Dropped multi‑parcel rows: {before-len(df):,}")

    # Exclude likely new construction
    dropped_newbuild = 0
    if args.exclude_newbuild.lower().startswith("y"):
        mask_new = flag_newbuild(df)
        dropped_newbuild = int(mask_new.sum())
        df = df[~mask_new].copy()
        log(f"Dropped likely new‑construction rows: {dropped_newbuild:,}")

    kept = len(df)
    log(f"Kept rows for map: {kept:,} (from {total0:,})")

    # Prepare weights
    df["DELTA_ABS"] = to_float(df.get("DELTA_ABS"))
    df["DELTA_PCT"] = to_float(df.get("DELTA_PCT"))
    df["MONTHS_BETWEEN"] = to_float(df.get("MONTHS_BETWEEN"))
    # For combined layer, try to use SITUS_ZIP if available
    zip_counts = None
    if "SITUS_ZIP" in df.columns:
        zip_counts = df.groupby("SITUS_ZIP")["SITUS_ZIP"].transform("count").astype(float)
        zmin, zmax = zip_counts.min(), zip_counts.max()
        if pd.notna(zmax) and zmax>zmin:
            zip_norm = (zip_counts - zmin)/(zmax - zmin)
        else:
            zip_norm = pd.Series(1.0, index=df.index)
    else:
        zip_norm = pd.Series(1.0, index=df.index)

    w_count = pd.Series(1.0, index=df.index)
    w_abs   = normalize_abs_log(df["DELTA_ABS"])              # log-scaled abs $
    w_pct   = normalize_pct(df["DELTA_PCT"])                  # 0..1
    w_fast  = inv_months(df["MONTHS_BETWEEN"], cap=18.0)      # shorter holds heavier
    w_combo = (w_abs * zip_norm).clip(0,1).fillna(0.0)        # volume×profit

    # Outliers by percentile (on original, not log)
    def mask_top(series, pct=99.0):
        s = to_float(series)
        if s.dropna().empty: return pd.Series(False, index=s.index)
        thr = np.nanpercentile(s.dropna(), pct)
        return s >= thr
    m_top_abs = mask_top(df["DELTA_ABS"], 99.0)
    m_top_pct = mask_top(df["DELTA_PCT"], 99.0)

    # Map
    m = folium.Map(location=[args.center_lat, args.center_lon],
                   zoom_start=args.zoom, tiles="CartoDB positron", control_scale=True)

    log("Building layers...")
    add_layer(m, df, w_count, "Flip Count", show=True)
    add_layer(m, df, w_abs,   "Δ$ (log‑scaled)")
    add_layer(m, df, w_pct,   "Δ% (0–1)")
    add_layer(m, df, w_fast,  "Fast Flips (shorter holds heavier)")
    add_layer(m, df, w_combo, "Volume × Profit (ZIP‑normalized × Δ$)")
    if m_top_abs.any(): add_layer(m, df[m_top_abs], pd.Series(1.0, index=df[m_top_abs].index), "Outliers — Top 1% Δ$")
    if m_top_pct.any(): add_layer(m, df[m_top_pct], pd.Series(1.0, index=df[m_top_pct].index), "Outliers — Top 1% Δ%")


    # Address overlay (appears only when zoomed in)
    if args.show_addresses.lower().startswith("y"):
        add_address_layer(
            m,
            df,
            address_col=args.address_col,
            zoom_threshold=args.address_zoom,
            labels=args.address_labels,
            max_points=args.address_max_points,
        )

    folium.LayerControl(collapsed=False, position="topright").add_to(m)
    out_html = os.path.join(out_dir, "flip_heatmap_layers_plus_v2.html")
    m.save(out_html)
    log(f"Wrote → {out_html}")
    # Summary print (helps you see the effect)
    print("\n=== Summary ===")
    print(f"Total input rows:   {total0:,}")
    if 'TR_MULTI_PARCEL' in df.columns:
        print(f"Dropped multi‑parcel: {'(enabled)' if args.drop_multi_parcel.lower().startswith('y') else '(disabled)'}")
    print(f"Dropped new‑builds: {dropped_newbuild:,} (exclude_newbuild={args.exclude_newbuild})")
    print(f"Rows on map:        {kept:,}")

if __name__ == "__main__":
    main()
