import argparse
import json
import os
import sys
import warnings

import matplotlib.pyplot as plt
import pandas as pd
import psycopg2

# Suppress warnings often occurring with matplotlib/pandas version mismatches
warnings.filterwarnings('ignore')

# --- Global configuration (will be overridden inside the main loop) ---
YLIM = False
RPS_YLIMIT = 250
LATENCY_YLIMIT = 250000

# ----------------------------------------------------------------------
# Database access
# ----------------------------------------------------------------------


def get_db_connection():
    """Establishes and returns a connection to the PostgreSQL database."""
    try:
        conn = psycopg2.connect(
            host="postgres.marcos-travasso.dev.br",
            port=5435,
            dbname="postgres",
            user="tcc_readonly_user",
            password="Umbrella-Crop4-Prompter",
        )
        return conn
    except Exception as e:
        print(f"Error connecting to database: {e}")
        sys.exit(1)


def fetch_data_from_db(correlation_ids):
    """
    Fetches latency data from tcc_requests table for given correlation IDs.
    Returns a dict[cid] -> DataFrame[timestamp, latency].
    """
    conn = get_db_connection()
    data_map = {}

    query = """
        SELECT start_time AS timestamp,
               elapsed_ms AS latency,
               correlation_id
        FROM tcc_requests
        WHERE correlation_id IN %s
        ORDER BY start_time ASC
    """

    try:
        df = pd.read_sql(query, conn, params=(tuple(correlation_ids),))

        if df.empty:
            print("No data found for the provided Correlation IDs.")
            return {}

        # Split result per correlation_id
        for cid in correlation_ids:
            subset = df[df["correlation_id"] == cid].copy()
            if subset.empty:
                continue

            subset["timestamp"] = pd.to_datetime(
                subset["timestamp"], utc=True, infer_datetime_format=True
            )
            # truncate to seconds, like the old script
            subset["timestamp"] = subset["timestamp"].dt.floor("S")
            subset["latency"] = pd.to_numeric(subset["latency"], errors="coerce")
            subset = subset.dropna(subset=["latency"])
            data_map[cid] = subset[["timestamp", "latency"]]

        return data_map
    except Exception as e:
        print(f"Error executing query: {e}")
        return {}
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Processing (similar to old get_forced_resampled_percentiles_df)
# ----------------------------------------------------------------------


def get_forced_resampled_percentiles_df(df, resample_window):
    """
    Calculates percentiles (P50, P95, P99) and Total_Requests per window.
    Returns DataFrame indexed by relative_time_seconds.
    """
    df = df.copy()
    df = df.set_index("timestamp")

    t0 = df.index.min()
    resampled = df["latency"].resample(resample_window)

    percentiles_df = resampled.agg(
        {
            "P50": lambda x: x.quantile(0.50),
            "P95": lambda x: x.quantile(0.95),
            "P99": lambda x: x.quantile(0.99),
            "Total_Requests": "count",
        }
    )
    percentiles_df.dropna(subset=["P95"], inplace=True)
    percentiles_df["relative_time_seconds"] = (
        percentiles_df.index - t0
    ).total_seconds()
    return percentiles_df.set_index("relative_time_seconds")


# ----------------------------------------------------------------------
# Plotting (mirrors old script naming/behavior where reasonable)
# ----------------------------------------------------------------------


def plot_percentiles(percentiles_df, name, directory="."):
    """Plots latency percentiles (P50, P95, P99) and saves PNG."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 7))
    plt.plot(
        percentiles_df.index,
        percentiles_df["P99"],
        label="Latency P99",
        color="orange",
        linestyle="--",
    )
    plt.plot(
        percentiles_df.index,
        percentiles_df["P95"],
        label="Latency P95",
        color="red",
    )
    plt.plot(
        percentiles_df.index,
        percentiles_df["P50"],
        label="Latency P50",
        color="blue",
    )

    plt.title(
        f"Latency Percentiles over Time (Window: {RESAMPLE_WINDOW}) - {name}"
    )
    plt.xlabel("Elapsed time (seconds from T0)")
    plt.ylabel("Duration (ms)")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_rps(percentiles_df, name, directory="."):
    """Plots Requests Per Second based on Total_Requests and window."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 4))

    window_seconds = pd.Timedelta(RESAMPLE_WINDOW).total_seconds()
    if window_seconds == 0:
        window_seconds = 1

    rps = percentiles_df["Total_Requests"] / window_seconds
    plt.plot(
        percentiles_df.index,
        rps,
        label="Requests Per Second (RPS)",
        color="purple",
    )

    plt.title(f"Throughput (RPS) over Time (Window: {RESAMPLE_WINDOW}) - {name}")
    plt.xlabel("Elapsed time (seconds from T0)")
    plt.ylabel("RPS")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_histogram_individual(raw_df, name, directory="."):
    """Plots per\-ID histogram of request duration."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"histogram_duration_{name}.png")

    plt.figure(figsize=(14, 6))
    raw_df["latency"].plot(
        kind="hist", bins=50, edgecolor="black", color="teal", alpha=0.7
    )
    plt.title(f"Request Duration Distribution (Histogram) - {name}")
    plt.xlabel("Duration (ms)")
    plt.ylabel("Frequency (Requests)")
    plt.grid(axis="y", alpha=0.7)
    plt.tight_layout()
    plt.savefig(filename)
    plt.close()


def plot_percentiles_combined(percentiles_df, name, directory="."):
    """Plots combined average percentiles."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 7))
    plt.plot(
        percentiles_df["P99"],
        label="Latency P99",
        color="orange",
        linestyle="--",
    )
    plt.plot(percentiles_df["P95"], label="Latency P95", color="red")
    plt.plot(percentiles_df["P50"], label="Latency P50", color="blue")

    plt.title(
        f"Latency Percentiles over Time (Combined Average, Window: {RESAMPLE_WINDOW}) - {name}"
    )
    plt.xlabel("Elapsed time (seconds from T0)")
    plt.ylabel("Duration (ms)")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_rps_combined(percentiles_df, name, directory="."):
    """Plots combined average RPS."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 4))

    window_seconds = pd.Timedelta(RESAMPLE_WINDOW).total_seconds()
    if window_seconds == 0:
        window_seconds = 1

    rps = percentiles_df["Total_Requests"] / window_seconds
    plt.plot(percentiles_df.index, rps, label="Average RPS", color="purple")

    plt.title(
        f"Throughput (RPS) over Time (Combined Average, Window: {RESAMPLE_WINDOW}) - {name}"
    )
    plt.xlabel("Elapsed time (seconds from T0)")
    plt.ylabel("RPS")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_histogram_combined(raw_dfs, name, directory="."):
    """Combined histogram for all correlation IDs."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"histogram_duration_{name}.png")

    combined_df = pd.concat(raw_dfs)
    plt.figure(figsize=(14, 6))
    combined_df["latency"].plot(
        kind="hist", bins=50, edgecolor="black", color="teal", alpha=0.7
    )
    plt.title(f"Request Duration Distribution (Combined Histogram) - {name}")
    plt.xlabel("Duration (ms)")
    plt.ylabel("Frequency (Requests)")
    plt.grid(axis="y", alpha=0.7)
    plt.tight_layout()
    plt.savefig(filename)
    plt.close()


# ----------------------------------------------------------------------
# Main (mirrors structure of automated_analysis_latency.py)
# ----------------------------------------------------------------------


def parse_args():
    parser = argparse.ArgumentParser(description="Latency analysis script (DB)")
    parser.add_argument('--dir', type=str, required=True)
    return parser.parse_args()


def main():
    global RESAMPLE_WINDOW

    args = parse_args()
    windows = ["1s", "5s", "10s", "30s", "60s"]
    metadata_path = os.path.join(args.dir, "metadata.json")
    with open(metadata_path, "r", encoding="utf-8") as f:
        metadata = json.load(f)

    CORRELATION_IDS = metadata.get("correlation_ids", [])
    OUTPUT_DIR = args.dir

    print(f"Using correlation IDs: {CORRELATION_IDS}")

    for RESAMPLE_WINDOW in windows:
        data_map = fetch_data_from_db(CORRELATION_IDS)
        if not data_map:
            print("No data returned for this window. Skipping.")
            continue

        aggregated_dfs = []
        raw_duration_dfs = []

        # Per\-ID processing and plots
        for cid, df in data_map.items():
            raw_duration_dfs.append(df.copy())

            analysis_df = get_forced_resampled_percentiles_df(
                df, RESAMPLE_WINDOW
            )
            aggregated_dfs.append(analysis_df)

            individual_dir = os.path.join(OUTPUT_DIR, "raw_runs_plots", "<metric>", RESAMPLE_WINDOW)

            plot_percentiles(analysis_df, cid, directory=individual_dir.replace("<metric>", "percentiles_by_start"))
            plot_rps(analysis_df, cid, directory=individual_dir.replace("<metric>", "rps_by_start"))
            # plot_histogram_individual(df, name, directory=individual_dir)

        # Combined average if more than one ID
        if len(aggregated_dfs) > 1:
            aligned = pd.concat(aggregated_dfs)
            combined_avg = aligned.groupby(level=0).mean().reset_index()
            combined_avg = combined_avg.set_index("relative_time_seconds")

            combined_dir = os.path.join(OUTPUT_DIR, "summary_plots", "<metric>")
            combined_name = f"combined_{RESAMPLE_WINDOW}"

            plot_percentiles_combined(combined_avg, RESAMPLE_WINDOW, directory=combined_dir.replace("<metric>", "percentiles_by_start"))
            plot_rps_combined(combined_avg, RESAMPLE_WINDOW, directory=combined_dir.replace("<metric>", "rps_by_start"))
            # plot_histogram_combined(raw_duration_dfs, combined_name, directory=combined_dir)



if __name__ == "__main__":
    main()
