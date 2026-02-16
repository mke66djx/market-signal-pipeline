# -*- coding: utf-8 -*-
"""
master_pipeline.py
Orchestrates: flip detection -> geocode (cache/API/skip) -> heatmap.
-------------------------------------------------------------------
"""

import argparse, os, shlex, subprocess, sys


def log(msg):
    from datetime import datetime
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [pipeline] {msg}", flush=True)


def run(cmd, check=True):
    log(f"Running: {' '.join(shlex.quote(c) for c in cmd)}")
    res = subprocess.run(cmd, text=True, capture_output=True)
    if res.stdout: print(res.stdout)
    if res.returncode != 0:
        if res.stderr: print(res.stderr)
        if check:
            raise RuntimeError(f"Command failed with code {res.returncode}")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base_dir", required=True)
    ap.add_argument("--transfers_csv", default="two_year_transfers_WITH_all_merged_data.csv")
    ap.add_argument("--geocode_mode", choices=["cache", "api", "skip"], default="cache")
    ap.add_argument("--api_key", help="Google Maps API Key (required for 'api' mode)")
    ap.add_argument("--ready_infile", help="Skip Step 1 and use this flips_geocode_ready CSV")
    ap.add_argument("--geocoded_infile", help="Skip Step 2 and use this geocoded CSV")
    ap.add_argument("--months_window", type=int, default=18)
    ap.add_argument("--min_abs_delta", type=float, default=50000.0)
    ap.add_argument("--min_pct_delta", type=float, default=0.20)
    ap.add_argument("--exclude_newbuild", default="n") # PRECISION CHANGE: Default to 'n'
    ap.add_argument("--drop_multi_parcel", default="y")
    ap.add_argument("--show_addresses", default="y", help="y/n — show address points when zoomed in (heatmap; default y)")
    ap.add_argument("--address_zoom", type=int, default=16, help="Zoom threshold for address overlay (default 16)")
    ap.add_argument("--address_col", default="ADDRESS_STRING", help="Column for address labels (default ADDRESS_STRING)")
    ap.add_argument("--address_labels", default="n", help="y/n — show permanent address labels (default n)")
    ap.add_argument("--address_max_points", type=int, default=5000, help="Max address points to plot (default 5000)")
    args = ap.parse_args()

    BASE = args.base_dir
    OUT = os.path.join(BASE, "outputs")
    os.makedirs(OUT, exist_ok=True)

    # File paths
    DETECTOR = os.path.join(BASE, "sac_pipeline", "detect_flips.py")
    REBUILD = os.path.join(BASE, "sac_pipeline", "rebuild_geocoded_from_cache.py")
    GEOCODE = os.path.join(BASE, "sac_pipeline", "geocode_api.py")
    LAYERS2 = os.path.join(BASE, "sac_pipeline", "heatmap_layers.py")

    # ---------- Step 1: Detection ----------
    if not args.ready_infile:
        if not os.path.isfile(DETECTOR): raise FileNotFoundError(DETECTOR)
        cmd = [
            "python", DETECTOR,
            "--base_dir", BASE,
            "--transfers_csv", args.transfers_csv,
            "--months_window", str(args.months_window),
            "--min_abs_delta", str(args.min_abs_delta),
            "--min_pct_delta", str(args.min_pct_delta)
        ]
        run(cmd)
        # We now process BOTH files produced by Step 1
        ready_files = [
            {"ready": "flips_geocode_ready_18m.csv", "label": "standard"},
            {"ready": "developer_geocode_ready_18m.csv", "label": "developer"}
        ]
    else:
        ready_files = [{"ready": os.path.basename(args.ready_infile), "label": "standard"}]

    # ---------- Step 2 & 3 Loop ----------
    for item in ready_files:
        label = item['label']
        ready_filename = item['ready']
        geocoded_filename = f"{label}_geocoded_18m_nomp.csv"

        if not os.path.isfile(os.path.join(OUT, ready_filename)):
            log(f"Skipping {label}: {ready_filename} not found.")
            continue

        log(f"--- Processing {label.upper()} Pipeline ---")

        # ---------- Step 2: Geocoding / Rebuild ----------
        if args.geocoded_infile:
            geocoded_filename = os.path.basename(args.geocoded_infile)
        else:
            if args.geocode_mode == "cache":
                cmd = [
                    "python", REBUILD, "--base_dir", BASE,
                    "--infile_detected", ready_filename,
                    "--cache", os.path.join("data","cache","geocode_cache.csv"),
                    "--outfile", os.path.join("outputs", geocoded_filename)
                ]
                run(cmd)
            elif args.geocode_mode == "api":
                cmd = [
                    "python", GEOCODE, "--base_dir", BASE,
                    "--infile", ready_filename,
                    "--outfile", os.path.join("outputs", geocoded_filename),
                    "--cache", os.path.join("data","cache","geocode_cache.csv"),
                ]
                if args.api_key: cmd.extend(["--api_key", args.api_key])
                run(cmd)

        # ---------- Step 3: Heatmap ----------
        if os.path.isfile(LAYERS2):
            cmd = [
                "python", LAYERS2, "--base_dir", BASE,
                "--infile", geocoded_filename,
                "--exclude_newbuild", args.exclude_newbuild,
                "--drop_multi_parcel", args.drop_multi_parcel,
                "--show_addresses", args.show_addresses,
                "--address_zoom", str(args.address_zoom),
                "--address_col", args.address_col,
                "--address_labels", args.address_labels,
                "--address_max_points", str(args.address_max_points)
            ]
            run(cmd)
            
            # Save final map with unique name
            map_src = os.path.join(OUT, "flip_heatmap_layers_plus_v2.html")
            map_dst = os.path.join(OUT, f"{label}_flip_heatmap.html")
            if os.path.exists(map_src):
                import shutil
                shutil.move(map_src, map_dst)
                log(f"✅ Success! {label.capitalize()} Heatmap: {map_dst}")

if __name__ == "__main__":
    main()