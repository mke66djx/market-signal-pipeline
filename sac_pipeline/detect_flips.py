# -*- coding: utf-8 -*-
# Detect flips within a window (default 18 months), DROP multi-parcel transfers,
# fix date parsing (YYMMDD & YYYYMMDD), use TR_STAMP_CONV/STAMP_CONV as price,
# and write:
#    outputs/flips_detected_18m.csv
#    outputs/developer_detected_18m.csv (New Builds / Raw Land)
# Run:
#    python detect_flips_18m_v4_nomp_addrfix.py --base_dir BASE --transfers_csv Two_Year_Transfer_List.xlsx --months_window 18

import argparse, os, re, math
import pandas as pd
import numpy as np

# --- PRECISION CHANGE: Split keywords to separate big builders from small flippers ---
# Strong indicators of major development or new construction
MAJOR_DEV_PAT = re.compile(r"\b(CREST|LENNAR|HORTON|PULTE|TOLL|BEAZER|CENTEX|KB\s?HOME)\b", re.I)

def log(msg): print(f"[{pd.Timestamp.now().strftime('%H:%M:%S')}] {msg}")

def to_num(x):
    return pd.to_numeric(pd.Series(x).astype(str).str.replace(",", ""), errors="coerce")

def parse_date_col(s):
    # Accept: YYMMDD (e.g. 250228) and YYYYMMDD (e.g. 20250228) and mm/dd/yyyy HH:MM
    s = pd.Series(s).astype(str).str.strip()
    out = pd.to_datetime(s, errors="coerce", infer_datetime_format=True)
    # Try YYMMDD explicitly where length==6 and numeric
    mask6 = s.str.fullmatch(r"\d{6}", na=False)
    if mask6.any():
        def yy6_to_date(val):
            y = int(val[:2])
            year = 1900 + y if y >= 70 else 2000 + y
            m = int(val[2:4]);
            d = int(val[4:6])
            try:
                return pd.Timestamp(year=year, month=m, day=d)
            except Exception:
                return pd.NaT

        out.loc[mask6] = s[mask6].apply(yy6_to_date)
    # Try YYYYMMDD where length==8 and numeric
    mask8 = s.str.fullmatch(r"\d{8}", na=False)
    if mask8.any():
        def yyyymmdd(val):
            try:
                return pd.to_datetime(val, format="%Y%m%d", errors="coerce")
            except Exception:
                return pd.NaT

        out.loc[mask8] = s[mask8].apply(yyyymmdd)
    return out


def canonical_address(row):
    sa = (row.get("SITUS_ADDRESS") or row.get("SITUS") or "").strip()
    city = (row.get("SITUS_CITY") or "").strip()
    zipc = (row.get("SITUS_ZIP") or "").strip()

    parts = []
    if sa: parts.append(sa)
    if city: parts.append(city)
    if zipc: parts.append(f"CA {zipc}")

    if sa and not city and not zipc:
        if "SACRAMENTO" not in sa.upper():
            parts.append("SACRAMENTO")
            parts.append("CA")

    addr = ", ".join([p for p in parts if p])
    addr = re.sub(r"\s+", " ", addr)
    addr = re.sub(r"\s*,\s*", ", ", addr)
    return addr.upper()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_dir", required=True)
    ap.add_argument("--transfers_csv", required=True)
    ap.add_argument("--months_window", type=int, default=18)
    ap.add_argument("--min_abs_delta", type=float, default=50000.0)
    ap.add_argument("--min_pct_delta", type=float, default=0.20)
    ap.add_argument("--require_price_increase", action="store_true")
    args = ap.parse_args()

    base = args.base_dir
    outdir = os.path.join(base, "outputs")
    os.makedirs(outdir, exist_ok=True)

    candidates = [
    # absolute paths are respected
    args.transfers_csv if os.path.isabs(args.transfers_csv) else os.path.join(base, args.transfers_csv),
    # common project locations
    os.path.join(base, "data", args.transfers_csv),
    os.path.join(base, "data", "inputs", args.transfers_csv),
    os.path.join(base, "data", "processed", args.transfers_csv),
    os.path.join(outdir, args.transfers_csv),
]

    src = next((p for p in candidates if os.path.isfile(p)), None)
    if not src:
        raise FileNotFoundError(f"Cannot find transfers CSV at: {candidates}")

    log(f"Loading transfers: {src}")
    if src.endswith('.xlsx'):
        df = pd.read_excel(src)
    else:
        df = pd.read_csv(src, dtype=str, encoding="utf-8-sig")

    # --- VERIFICATION: COLUMN HEADERS ---
    print(f"\n[VERIFY] Source CSV Columns: {df.columns.tolist()}\n")

    # Price Waterfall
    price_candidates = ["TR_STAMP_CONV", "STAMP_CONV", "CONSIDERATION", "SALE_PRICE", "IRS_STAMP_AMOUNT"]
    df["SALE_PRICE"] = np.nan
    for cand in price_candidates:
        if cand in df.columns:
            df["SALE_PRICE"] = to_num(df[cand])
            log(f"Using {cand} for Sale Price")
            break

    # Date Waterfall
    date_candidates = ["TR_EVENT_DT", "EVENT_DT", "TR_RECORDING_DATE", "RECORDING_DATE", "RECORDERS_DATE", "VALUE_DT"]
    df["SALE_DATE"] = pd.NaT
    for c in date_candidates:
        if c in df.columns:
            parsed = parse_date_col(df[c])
            df["SALE_DATE"] = df["SALE_DATE"].fillna(parsed)
            if df["SALE_DATE"].notna().any():
                log(f"Using {c} for Sale Date")
                break

    if "SALE_PRICE" not in df.columns or df["SALE_PRICE"].isna().all():
        raise RuntimeError("Could not find or parse any price columns.")

    df = df.dropna(subset=["SALE_DATE", "SALE_PRICE"]).copy()

    # DROP multi-parcel
    mp_col = "TR_MULTI_PARCEL" if "TR_MULTI_PARCEL" in df.columns else "MULTI_PARCEL"
    if mp_col in df.columns:
        before = len(df)
        mask_mp = df[mp_col].astype(str).str.strip().str.upper().isin(["1", "Y", "T", "TRUE"])
        df = df[~mask_mp].copy()
        log(f"Dropped multi-parcel transfers: {before - len(df):,}")

    key = "PARCEL_NUMBER" if "PARCEL_NUMBER" in df.columns else "APN_NORM"
    if key not in df.columns:
        raise RuntimeError(f"Missing parcel identifier. Columns are: {df.columns.tolist()}")

    df = df.sort_values([key, "SALE_DATE"]).reset_index(drop=True)

    recs = []     # Standard flips
    dev_recs = [] # Developer / New Build flips

    for pid, g in df.groupby(key, sort=False):
        g = g.sort_values("SALE_DATE")
        if len(g) < 2: continue
        dates = g["SALE_DATE"].tolist()
        prices = g["SALE_PRICE"].tolist()
        rows = g.to_dict("records")
        for i in range(len(g) - 1):
            d1, d2 = dates[i], dates[i + 1]
            p1, p2 = prices[i], prices[i + 1]
            if pd.isna(p1) or pd.isna(p2): continue

            days = (d2 - d1).days
            months = days / 30.436875
            if 0 < months <= args.months_window + 1e-9:
                delta_abs = p2 - p1
                delta_pct = (delta_abs / p1) if p1 and p1 != 0 else np.nan
                
                if (abs(delta_abs) >= args.min_abs_delta) or (
                        not pd.isna(delta_pct) and delta_pct >= args.min_pct_delta):
                    if args.require_price_increase and delta_abs <= 0: continue
                    
                    base_row = rows[i + 1]

                    # --- PRECISION CHANGE: Characterize using EFFECTIVE_YEAR ---
                    # We look for EFFECTIVE_YEAR from the raw data and map it to YEAR_BUILT for downstream
                    eff_raw = base_row.get("EFFECTIVE_YEAR")
                    # downstream scripts (heatmap) look for "YEAR_BUILT"
                    final_yb = eff_raw 

                    # VERIFICATION PRINT: Trace your specific parcel
                    if pid == "002-0086-015-0000":
                        print(f"--- [DEBUG] Parcel: {pid} ---")
                        print(f"Raw EFFECTIVE_YEAR from data: {eff_raw}")
                        print(f"Final Mapped YEAR_BUILT used: {final_yb}")

                    out = {
                        "PARCEL_NUMBER": pid,
                        "FIRST_SALE_DATE": d1.date().isoformat(),
                        "SECOND_SALE_DATE": d2.date().isoformat(),
                        "DAYS_BETWEEN": int(days),
                        "MONTHS_BETWEEN": round(months, 2),
                        "FIRST_PRICE": float(p1),
                        "SECOND_PRICE": float(p2),
                        "DELTA_ABS": float(delta_abs),
                        "DELTA_PCT": float(delta_pct) if not pd.isna(delta_pct) else np.nan,
                        "SITUS": base_row.get("SITUS") or base_row.get("SITUS_ADDRESS") or "",
                        "SITUS_CITY": base_row.get("SITUS_CITY") or "",
                        "SITUS_ZIP": base_row.get("SITUS_ZIP") or "",
                        "LAND_USE": base_row.get("LAND_USE") or base_row.get("USE_CODE") or "",
                        "YEAR_BUILT": final_yb,
                        "EFFECTIVE_YEAR": eff_raw,
                        "LAND_VALUE": base_row.get("LAND"),
                        "IMPROVEMENT_VALUE": base_row.get("IM"),
                    }
                    out["ADDRESS_STRING"] = canonical_address(out)
                    
                    # --- SMART DETECTION: REFINED FOR ACCURACY ---
                    is_dev = False
                    is_new_build = False
                    is_raw_land = False
                    
                    # 1. Year Built Logic (Using final_yb which is now EFFECTIVE_YEAR)
                    if final_yb and pd.notna(final_yb):
                        try:
                            if abs(float(final_yb) - d2.year) <= 1: 
                                is_new_build = True
                                is_dev = True
                        except: pass
                    
                    # 2. Raw Land Logic (Improvement Value < 10% of total)
                    try:
                        lv = float(out.get("LAND_VALUE") or 0)
                        iv = float(out.get("IMPROVEMENT_VALUE") or 0)
                        if (lv + iv) > 0 and (iv / (lv + iv)) < 0.10: 
                            is_raw_land = True
                            is_dev = True
                    except: pass
                    
                    # 3. Refined Keyword Logic
                    grantor = str(base_row.get("TR_GRANTOR", "")).upper()
                    grantee = str(base_row.get("TR_GRANTEE", "")).upper()
                    
                    # If it has a MAJOR builder name, it's a developer
                    if MAJOR_DEV_PAT.search(grantor) or MAJOR_DEV_PAT.search(grantee):
                        is_dev = True
                    
                    # If it's just a generic LLC/INC but NOT a new build/raw land,
                    # we keep it as a STANDARD flip.
                    
                    if is_dev:
                        dev_recs.append(out)
                    else:
                        recs.append(out)

    # --- Output Files (Maintaining existing functionality) ---
    flips = pd.DataFrame.from_records(recs)
    log(f"Detected STANDARD flips: {len(flips):,}")
    flips.to_csv(os.path.join(outdir, "flips_detected_18m.csv"), index=False, encoding="utf-8-sig")

    if len(flips):
        georc = flips.copy()
        georc["ADDRESS_STRING"] = georc.apply(canonical_address, axis=1)
        georc = georc.drop_duplicates(subset=["PARCEL_NUMBER", "ADDRESS_STRING"]).reset_index(drop=True)
    else:
        georc = flips.copy()
    georc.to_csv(os.path.join(outdir, "flips_geocode_ready_18m.csv"), index=False, encoding="utf-8-sig")
    
    dev_df = pd.DataFrame.from_records(dev_recs)
    log(f"Detected DEVELOPER flips (New Builds): {len(dev_df):,}")
    dev_df.to_csv(os.path.join(outdir, "developer_detected_18m.csv"), index=False, encoding="utf-8-sig")
    
    if len(dev_df):
        dev_geo = dev_df.copy()
        dev_geo["ADDRESS_STRING"] = dev_geo.apply(canonical_address, axis=1)
        dev_geo = dev_geo.drop_duplicates(subset=["PARCEL_NUMBER", "ADDRESS_STRING"]).reset_index(drop=True)
    else:
        dev_geo = dev_df.copy()
    dev_geo.to_csv(os.path.join(outdir, "developer_geocode_ready_18m.csv"), index=False, encoding="utf-8-sig")

if __name__ == "__main__":
    main()