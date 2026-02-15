#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rebuild_geocoded_from_cache_v4d_nomp.py
Enhancements over v4c:
- Adds Stage C: STREET + CITY (normalized)
- Adds Stage D: STREET only (last resort; dedup)
- Broader city/zip autodetect in cache
- Extra debug outputs for each key
"""

import argparse, sys, os, re, csv
import pandas as pd
from pathlib import Path


def resolve_rel(base: Path, p: str, *, default_subdir: str | None = None) -> Path:
    """Resolve a path argument.

    - Absolute paths are returned as-is.
    - Relative paths are interpreted relative to base (subfolders preserved, e.g. data/cache/... ).
    - If the resolved path doesn't exist and default_subdir is provided, also try base/default_subdir/<basename>.
    """
    pth = Path(p)
    if pth.is_absolute():
        return pth
    cand = base / pth
    if cand.exists():
        return cand
    if default_subdir:
        cand2 = base / default_subdir / pth.name
        if cand2.exists():
            return cand2
    return cand

pd.set_option("display.max_columns", 200)

def log(msg):
    from datetime import datetime
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

def read_csv_smart(path):
    for enc in ["utf-8", "utf-8-sig", "cp1252"]:
        try:
            return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        except Exception as e:
            last = e
    raise last

USPS_MAP = {
    "STREET":"ST","ST.":"ST","ST ":"ST ",
    "AVENUE":"AVE","AVE.":"AVE",
    "ROAD":"RD","RD.":"RD",
    "DRIVE":"DR","DR.":"DR",
    "LANE":"LN","LN.":"LN",
    "COURT":"CT","CT.":"CT",
    "PLACE":"PL","PL.":"PL",
    "BOULEVARD":"BLVD","BLVD.":"BLVD",
    "PARKWAY":"PKWY","PKWY.":"PKWY",
    "CIRCLE":"CIR","CIR.":"CIR",
    "TERRACE":"TER","TER.":"TER",
    "HIGHWAY":"HWY","HWY.":"HWY",
    "WAY":"WAY","TRAIL":"TRL","TRAIL.":"TRL",
    "DR":"DR","RD":"RD","LN":"LN","CT":"CT","PL":"PL","AVE":"AVE","BLVD":"BLVD","PKWY":"PKWY","CIR":"CIR","TER":"TER","HWY":"HWY","TRL":"TRL"
}
DIR_MAP = {"NORTH":"N","SOUTH":"S","EAST":"E","WEST":"W","NORTHEAST":"NE","NORTHWEST":"NW","SOUTHEAST":"SE","SOUTHWEST":"SW",
           "N.":"N","S.":"S","E.":"E","W.":"W","NE.":"NE","NW.":"NW","SE.":"SE","SW.":"SW"}

PUNCT_RE = re.compile(r"[^A-Z0-9 ]+")

def to_zip5(z):
    if not isinstance(z, str): 
        z = "" if pd.isna(z) else str(z)
    digits = re.sub(r"[^0-9]", "", z)
    return digits[:5] if digits else ""

def normalize_token(s):
    if not isinstance(s, str): s = ""
    s = s.upper().strip()
    s = PUNCT_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def normalize_full_address(s):
    s = normalize_token(s)
    parts = s.split(" ")
    out = []
    for w in parts:
        ww = USPS_MAP.get(w, DIR_MAP.get(w, w))
        out.append(ww)
    return " ".join(out)

def extract_house_street(addr):
    s = normalize_full_address(addr)
    s = re.sub(r"\b(APT|UNIT|STE|SUITE|#)\b.*", "", s).strip()
    s = re.sub(r"\sCA(\s|$).*", "", s)
    s = re.sub(r"\s[0-9]{5}(-[0-9]{4})?$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def best_detected_columns(df):
    addr_cols = ["ADDRESS_STRING","SITUS_ADDRESS_FULL","FULL_ADDRESS","ADDRESS","SITUS","SITUS_ADDRESS"]
    city_cols = ["SITUS_CITY","CITY"]
    zip_cols  = ["SITUS_ZIP","ZIP","ZIP5","POSTAL_CODE"]
    multi_cols = ["TR_MULTI_PARCEL","MULTI_PARCEL","MULTI","IS_MULTI"]
    found = {}
    for c in addr_cols:
        if c in df.columns: found["addr"]=c; break
    for c in city_cols:
        if c in df.columns: found["city"]=c; break
    for c in zip_cols:
        if c in df.columns: found["zip"]=c; break
    for c in multi_cols:
        if c in df.columns: found["multi"]=c; break
    return found

def best_cache_columns(df):
    lat_alts = ["lat","latitude","y"]
    lon_alts = ["lon","lng","longitude","x"]
    addr_alts= ["address","full_address","ADDRESS_STRING","address_string","addr"]
    street_alts=["street","house_street","primary_street"]
    zip_alts = ["zip","zip5","postal_code","zipcode"]
    city_alts= ["city","place","municipality","locality"]
    out = {}
    for c in lat_alts:
        if c in df.columns: out["lat"]=c; break
    for c in lon_alts:
        if c in df.columns: out["lon"]=c; break
    for c in addr_alts:
        if c in df.columns: out["address"]=c; break
    for c in street_alts:
        if c in df.columns: out["street"]=c; break
    for c in zip_alts:
        if c in df.columns: out["zip"]=c; break
    for c in city_alts:
        if c in df.columns: out["city"]=c; break
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_dir", required=True)
    ap.add_argument("--infile_detected", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--outfile", required=True)
    args = ap.parse_args()
    
    
    base = Path(args.base_dir)
    
    # Inputs default to outputs/, but we also accept paths relative to project root.
    det_path = resolve_rel(base, args.infile_detected, default_subdir="outputs")
    
    # Prefer the new location: data/cache/geocode_cache.csv (but stay backward compatible).
    cache_path = resolve_rel(base, args.cache, default_subdir=str(Path("data") / "cache"))
    if not cache_path.exists():
        cache_path = resolve_rel(base, args.cache, default_subdir="outputs")
    
    out_path = resolve_rel(base, args.outfile, default_subdir="outputs")
    
    log(f"Loading detected flips: {det_path}")
    det = read_csv_smart(det_path)
    log(f"Detected rows: {len(det):,}")

    cols = best_detected_columns(det)
    if "addr" not in cols:
        raise SystemExit(f"Could not find an address column in detected file. Have: {list(det.columns)[:20]}")
    addr_col = cols["addr"]
    city_col = cols.get("city", None)
    zip_col  = cols.get("zip", None)
    multi_col= cols.get("multi", None)

    if multi_col and multi_col in det.columns:
        mp = det[multi_col].fillna("").astype(str).str.strip().str.upper()
        mask_multi = (mp.isin(["Y","YES","TRUE","T","1"])) | (pd.to_numeric(mp, errors="coerce").fillna(0) > 0)
        multi_cnt = int(mask_multi.sum())
        det = det.loc[~mask_multi].copy()
        log(f"Multi-parcel rows flagged (TR_MULTI_PARCEL > 0 or truthy): {multi_cnt}")
        log(f"After parcel/address exclusion: kept {len(det):,}")
    else:
        log("No multi-parcel column found; keeping all rows.")

    det["_ZIP5"] = det[zip_col].map(to_zip5) if zip_col in det.columns else ""
    det["_CITY_N"] = det[city_col].map(normalize_token) if city_col in det.columns else ""
    det["_STREET"] = det[addr_col].map(extract_house_street)
    det["_ADDR_NORM"] = det[addr_col].map(normalize_full_address)
    det["_KEY_B"] = (det["_STREET"] + " " + det["_ZIP5"]).str.strip()
    det["_KEY_C"] = (det["_STREET"] + " " + det["_CITY_N"]).str.strip()
    det["_KEY_D"] = det["_STREET"].str.strip()

    log(f"Loading cache: {cache_path}")
    cache = read_csv_smart(cache_path)
    cc = best_cache_columns(cache)

    latc = cc.get("lat", None)
    lonc = cc.get("lon", None)
    if not latc or not lonc:
        lcands = [c for c in cache.columns if c.lower() in ("lat","latitude","y")]
        ocands = [c for c in cache.columns if c.lower() in ("lon","lng","longitude","x")]
        latc = lcands[0] if lcands else None
        lonc = ocands[0] if ocands else None
    if not latc or not lonc:
        raise SystemExit(f"Cache is missing latitude/longitude columns. Found columns: {list(cache.columns)[:20]}")

    addr_c = cc.get("address", None)
    street_c= cc.get("street", None)
    zip_c   = cc.get("zip", None)
    city_c  = cc.get("city", None)

    cache = cache.copy()
    cache["_ZIP5"] = cache[zip_c].map(to_zip5) if zip_c in cache.columns else ""
    cache["_CITY_N"] = cache[city_c].map(normalize_token) if city_c in cache.columns else ""

    if addr_c in cache.columns:
        cache["_ADDR_NORM"] = cache[addr_c].map(normalize_full_address)
        cache["_STREET"] = cache[addr_c].map(extract_house_street)
    elif street_c in cache.columns:
        cache["_ADDR_NORM"] = cache[street_c].map(normalize_full_address)
        cache["_STREET"] = cache[street_c].map(extract_house_street)
    else:
        maybe_addr_col = cache.columns[0]
        cache["_ADDR_NORM"] = cache[maybe_addr_col].map(normalize_full_address)
        cache["_STREET"] = cache[maybe_addr_col].map(extract_house_street)

    cache["_KEY_B"] = (cache["_STREET"] + " " + cache["_ZIP5"]).str.strip()
    cache["_KEY_C"] = (cache["_STREET"] + " " + cache["_CITY_N"]).str.strip()
    cache["_KEY_D"] = cache["_STREET"].str.strip()

    # Deduplicate per key
    cacheA = cache[["_ADDR_NORM", latc, lonc]].dropna().drop_duplicates("_ADDR_NORM")
    cacheB = cache[["_KEY_B", latc, lonc]].dropna().drop_duplicates("_KEY_B")
    cacheC = cache[["_KEY_C", latc, lonc]].dropna().drop_duplicates("_KEY_C")
    cacheD = cache[["_KEY_D", latc, lonc]].dropna().drop_duplicates("_KEY_D")

    # Stage A
    log("Attaching cached coordinates (A: exact normalized address)...")
    m = det.merge(cacheA, how="left", left_on="_ADDR_NORM", right_on="_ADDR_NORM")
    m = m.rename(columns={latc:"lat_A", lonc:"lon_A"})
    matched_A = m["lat_A"].notna() & m["lon_A"].notna()
    log(f"  matched A: {int(matched_A.sum())} / {len(m):,}")

    # Stage B (for the rest)
    log("Attaching cached coordinates (B: STREET + ZIP)...")
    todo_idx = m.index[~matched_A]
    mb = m.loc[todo_idx, ["_KEY_B"]].merge(cacheB, how="left", left_on="_KEY_B", right_on="_KEY_B")
    mb.index = todo_idx
    m.loc[todo_idx, "lat_B"] = mb.iloc[:, -2].values
    m.loc[todo_idx, "lon_B"] = mb.iloc[:, -1].values
    matched_B = m["lat_B"].notna() & m["lon_B"].notna()
    newly_B = (~matched_A) & matched_B
    log(f"  matched B (additional): {int(newly_B.sum())}")

    # Stage C: STREET + CITY
    log("Attaching cached coordinates (C: STREET + CITY)...")
    todo_idx = m.index[~(matched_A | matched_B)]
    mc = m.loc[todo_idx, ["_KEY_C"]].merge(cacheC, how="left", left_on="_KEY_C", right_on="_KEY_C")
    mc.index = todo_idx
    m.loc[todo_idx, "lat_C"] = mc.iloc[:, -2].values
    m.loc[todo_idx, "lon_C"] = mc.iloc[:, -1].values
    matched_C = m["lat_C"].notna() & m["lon_C"].notna()
    newly_C = (~(matched_A | matched_B)) & matched_C
    log(f"  matched C (additional): {int(newly_C.sum())}")

    # Stage D: STREET only (last resort)
    log("Attaching cached coordinates (D: STREET only, last-resort)...")
    todo_idx = m.index[~(matched_A | matched_B | matched_C)]
    md = m.loc[todo_idx, ["_KEY_D"]].merge(cacheD, how="left", left_on="_KEY_D", right_on="_KEY_D")
    md.index = todo_idx
    m.loc[todo_idx, "lat_D"] = md.iloc[:, -2].values
    m.loc[todo_idx, "lon_D"] = md.iloc[:, -1].values
    matched_D = m["lat_D"].notna() & m["lon_D"].notna()
    newly_D = (~(matched_A | matched_B | matched_C)) & matched_D
    log(f"  matched D (additional): {int(newly_D.sum())}")

    # Choose most robust available: B > C > A > D
    m["lat"] = m["lat_B"].where(matched_B, m["lat_C"].where(matched_C, m["lat_A"].where(matched_A, m["lat_D"])))
    m["lon"] = m["lon_B"].where(matched_B, m["lon_C"].where(matched_C, m["lon_A"].where(matched_A, m["lon_D"])))
    matched_total = m["lat"].notna() & m["lon"].notna()
    log(f"Total matched with coords: {int(matched_total.sum())} / {len(m):,}")

    # Output
    out_cols = list(det.columns) + ["lat","lon"]
    out = m[out_cols].copy()
    out_valid = out[matched_total].copy()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_valid.to_csv(out_path, index=False)
    log(f"Wrote: {out_path}")
    log(f"✅ [geocoded nomp] rows: {len(out_valid):,} | with valid lat/lon: {len(out_valid):,}")

    # Extra debug dumps
    dbg_dir = out_path.parent
    det_dbg = det[[addr_col] + ([city_col] if city_col else []) + ([zip_col] if zip_col else []) + ["_ADDR_NORM","_STREET","_ZIP5","_CITY_N","_KEY_B","_KEY_C","_KEY_D"]].head(30)
    det_dbg.to_csv(dbg_dir/"_debug_detected_keys_sample.csv", index=False)

    cache_dbg_cols = []
    for c in [addr_c, street_c, city_c, zip_c]:
        if c and c in cache.columns: cache_dbg_cols.append(c)
    cache_dbg = cache[cache_dbg_cols + ["_ADDR_NORM","_STREET","_ZIP5","_CITY_N","_KEY_B","_KEY_C","_KEY_D", latc, lonc]].head(30)
    cache_dbg.to_csv(dbg_dir/"_debug_cache_keys_sample.csv", index=False)
    log(f"Debug samples saved: {dbg_dir/'_debug_detected_keys_sample.csv'} | {dbg_dir/'_debug_cache_keys_sample.csv'}")

if __name__ == "__main__":
    pd.options.mode.chained_assignment = None
    main()
