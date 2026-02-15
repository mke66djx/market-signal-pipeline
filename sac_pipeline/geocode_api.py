# -*- coding: utf-8 -*-
"""
Geocode flips (with caching) using Google Maps Geocoding API.
Updated for Master Pipeline compatibility.
"""
import argparse, os, time, csv, sys, json, re
import pandas as pd
from urllib.parse import urlencode
from urllib.request import urlopen

def log(msg): 
    print(f"[{pd.Timestamp.now().strftime('%H:%M:%S')}] [geocoder] {msg}")

def build_query_addr(row):
    if isinstance(row.get("ADDRESS_STRING",""), str) and row["ADDRESS_STRING"].strip():
        return row["ADDRESS_STRING"].strip()
    # fallback to components
    parts = []
    for c in ("SITUS_ADDRESS","SITUS","SITUS_CITY","SITUS_ZIP"):
        val = str(row.get(c, "")).strip()
        if val and val.lower() != "nan":
            parts.append(val)
    return ", ".join(parts)

def geocode(addr, api_key):
    if not api_key:
        return None, None
    params = {
        "address": addr,
        "key": api_key
    }
    url = f"https://maps.googleapis.com/maps/api/geocode/json?{urlencode(params)}"
    try:
        with urlopen(url) as response:
            data = json.loads(response.read().decode())
            if data["status"] == "OK":
                loc = data["results"][0]["geometry"]["location"]
                return loc["lat"], loc["lng"]
            elif data["status"] == "OVER_QUERY_LIMIT":
                raise RuntimeError("OVER_QUERY_LIMIT")
            else:
                log(f"[WARN] Geocode failed for '{addr}': {data['status']}")
                return None, None
    except Exception as e:
        log(f"[ERROR] Connection error for '{addr}': {e}")
        return None, None

def load_cache(path):
    cache = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                addr = row.get("address")
                lat = row.get("lat")
                lon = row.get("lon")
                if addr and lat and lon:
                    try:
                        cache[addr] = (float(lat), float(lon))
                    except ValueError:
                        pass
    return cache

def save_cache(path, cache):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["address", "lat", "lon"])
        for addr, (lat, lon) in cache.items():
            writer.writerow([addr, lat, lon])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_dir", required=True)
    ap.add_argument("--api_key", default=os.environ.get("GOOGLE_MAPS_API_KEY"))
    ap.add_argument("--sleep", type=float, default=0.05)
    ap.add_argument("--max_requests", type=int, default=999999)
    ap.add_argument("--cache", default=os.path.join("data","cache","geocode_cache.csv"), help="Cache CSV path (relative to base_dir unless absolute)")
    # Added for pipeline compatibility
    ap.add_argument("--infile", help="Input filename in outputs/")
    ap.add_argument("--outfile", help="Output filename in outputs/")
    args = ap.parse_args()

    BASE = args.base_dir
    OUT = os.path.join(BASE, "outputs")
    
    # Resolve file paths based on pipeline input or defaults
    in_name = args.infile if args.infile else "flips_geocode_ready_18m.csv"
    out_name = args.outfile if args.outfile else "flips_geocoded_18m.csv"
    
    input_csv = os.path.join(OUT, in_name)
    output_csv = os.path.join(OUT, out_name)
    cachefile = args.cache
    if not os.path.isabs(cachefile):
        cachefile = os.path.join(BASE, cachefile)
    os.makedirs(os.path.dirname(cachefile), exist_ok=True)

    api_key = args.api_key
    if not api_key:
        log("[INFO] No API key provided. Will only use existing cache.")

    if not os.path.exists(input_csv):
        log(f"[ERROR] Input file missing: {input_csv}")
        return

    log(f"Loading flips: {input_csv}")
    df = pd.read_csv(input_csv, dtype=str, encoding="utf-8-sig")

    if "lat" not in df.columns: df["lat"] = ""
    if "lon" not in df.columns: df["lon"] = ""

    df["__ADDR__"] = df.apply(build_query_addr, axis=1)

    cache = load_cache(cachefile)
    log(f"Cache entries: {len(cache):,}")

    todo_mask = (df["lat"].astype(str).str.strip() == "") | (df["lon"].astype(str).str.strip() == "")
    todo = df[todo_mask].copy()
    log(f"Rows needing geocode: {len(todo):,}")

    done = 0
    for i, (idx, row) in enumerate(todo.iterrows(), start=1):
        if done >= args.max_requests: break
        addr = row["__ADDR__"]
        
        if addr in cache:
            lat, lon = cache[addr]
        elif api_key:
            try:
                lat, lon = geocode(addr, api_key)
            except RuntimeError as e:
                log(f"[RATE] {e} — backing off 60s...")
                time.sleep(60)
                lat, lon = geocode(addr, api_key)
            
            if lat and lon:
                cache[addr] = (lat, lon)
                if i % 25 == 0:
                    save_cache(cachefile, cache)
            time.sleep(args.sleep)
        else:
            lat, lon = None, None

        df.loc[idx, "lat"] = lat
        df.loc[idx, "lon"] = lon
        done += 1

    save_cache(cachefile, cache)
    # Heatmap script expects 'lat' and 'lon' as lowercase
    df.drop(columns=["__ADDR__"]).to_csv(output_csv, index=False, encoding="utf-8-sig")
    log(f"Geocoding session complete. Wrote: {output_csv}")

if __name__ == "__main__":
    main()