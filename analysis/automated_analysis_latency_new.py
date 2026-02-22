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
RESAMPLE_WINDOW = "1s"  # Default, updated in main loop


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
    Fetches latency data (start and end times) from tcc_requests table for given correlation IDs.
    Returns a dict[cid] -> DataFrame[start_time, end_time, latency].
    """
    conn = get_db_connection()
    data_map = {}

    # Select both start and end times
    query = """
        SELECT start_time,
               end_time,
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

            # Process start_time
            subset["start_time"] = pd.to_datetime(
                subset["start_time"], utc=True, infer_datetime_format=True
            )
            subset["start_time"] = subset["start_time"].dt.floor("S")

            # Process end_time
            subset["end_time"] = pd.to_datetime(
                subset["end_time"], utc=True, infer_datetime_format=True
            )
            subset["end_time"] = subset["end_time"].dt.floor("S")

            subset["latency"] = pd.to_numeric(subset["latency"], errors="coerce")
            subset = subset.dropna(subset=["latency"])

            # Keep both time columns
            data_map[cid] = subset[["start_time", "end_time", "latency"]]

        return data_map
    except Exception as e:
        print(f"Error executing query: {e}")
        return {}
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Processing
# ----------------------------------------------------------------------


def get_forced_resampled_percentiles_df(df, resample_window):
    """
    Calculates percentiles (P50, P95, P99) and Total_Requests per window.
    Returns DataFrame indexed by relative_time_seconds.
    Expects a 'timestamp' column in df.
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
# Plotting
# ----------------------------------------------------------------------


def plot_percentiles(percentiles_df, name, directory="."):
    """Plots latency percentiles (P50, P95, P99) and saves PNG."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 7))
    plt.plot(
        percentiles_df.index,
        percentiles_df["P99"],
        label="Latency p99",
        color="orange",
        linestyle="--",
    )
    plt.plot(
        percentiles_df.index,
        percentiles_df["P95"],
        label="Latency p95",
        color="red",
    )
    plt.plot(
        percentiles_df.index,
        percentiles_df["P50"],
        label="Latency p50",
        color="blue",
    )

    plt.title("Processing latency percentiles")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("Duration (in milliseconds)")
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

    plt.title(f"Processing throughput per second")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("RPS")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_percentiles_combined(percentiles_df, name, directory="."):
    """Plots combined average percentiles."""
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    plt.figure(figsize=(14, 7))
    plt.plot(
        percentiles_df["P99"],
        label="Latency p99",
        color="orange",
        linestyle="--",
    )
    plt.plot(percentiles_df["P95"], label="Latency p95", color="red")
    plt.plot(percentiles_df["P50"], label="Latency p50", color="blue")

    plt.title("Processing latency percentiles")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("Duration (in milliseconds)")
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

    plt.title("Processing throughput per second")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("RPS")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_boxplot_over_time(df, name, directory="."):
    """
    Plots latency boxplots over time, resampled by RESAMPLE_WINDOW.
    """
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    df = df.copy()
    df = df.set_index("timestamp")
    t0 = df.index.min()
    resampled = df["latency"].resample(RESAMPLE_WINDOW)

    boxplot_data = []
    times = []
    for time, group in resampled:
        if len(group) > 0:
            boxplot_data.append(group.values)
            times.append((time - t0).total_seconds())

    plt.figure(figsize=(14, 7))
    plt.boxplot(boxplot_data, positions=times, widths=0.8)
    plt.title("Latency boxplot over time")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("Duration (in milliseconds)")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(filename)
    plt.close()


def plot_boxplot_over_time_combined(dfs, name, directory="."):
    """
    Plots combined latency boxplots over time, resampled by RESAMPLE_WINDOW.
    """
    os.makedirs(directory, exist_ok=True)
    filename = os.path.join(directory, f"{name}.png")

    # Concatenate all DataFrames
    combined_df = pd.concat(dfs)
    combined_df = combined_df.copy()
    combined_df = combined_df.set_index("timestamp")
    t0 = combined_df.index.min()
    resampled = combined_df["latency"].resample(RESAMPLE_WINDOW)

    boxplot_data = []
    times = []
    for time, group in resampled:
        if len(group) > 0:
            boxplot_data.append(group.values)
            times.append((time - t0).total_seconds())

    plt.figure(figsize=(14, 7))
    plt.boxplot(boxplot_data, positions=times, widths=0.8)
    plt.title("Combined latency boxplot over time")
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel("Duration (in milliseconds)")
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(filename)
    plt.close()


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------


def parse_args():
    parser = argparse.ArgumentParser(description="Latency analysis script (DB)")
    parser.add_argument('--dir', type=str, required=True)
    return parser.parse_args()


def main():
    global RESAMPLE_WINDOW

    args = parse_args()
    windows = ["1s", "5s", "10s"]
    metadata_path = os.path.join(args.dir, "metadata.json")
    with open(metadata_path, "r", encoding="utf-8") as f:
        metadata = json.load(f)

    CORRELATION_IDS = metadata.get("correlation_ids", [])
    OUTPUT_DIR = args.dir

    print(f"Using correlation IDs: {CORRELATION_IDS}")

    # Fetch data once (contains both start_time and end_time)
    raw_data_map = fetch_data_from_db(CORRELATION_IDS)

    if not raw_data_map:
        print("No data returned from DB. Exiting.")
        return

    # Define the two modes of operation
    modes = [
        ("start_time", "by_start"),
        ("end_time", "by_end")
    ]

    for RESAMPLE_WINDOW in windows:
        for time_col, suffix in modes:
            # Prepare data for this specific mode (rename chosen column to 'timestamp')
            current_mode_data_map = {}
            for cid, df in raw_data_map.items():
                temp_df = df.copy()
                temp_df['timestamp'] = temp_df[time_col]
                current_mode_data_map[cid] = temp_df[['timestamp', 'latency']]

            aggregated_dfs = []

            # Per-ID processing and plots
            for cid, df in current_mode_data_map.items():
                analysis_df = get_forced_resampled_percentiles_df(
                    df, RESAMPLE_WINDOW
                )
                aggregated_dfs.append(analysis_df)

                individual_dir = os.path.join(OUTPUT_DIR, "raw_runs_plots", "<metric>", RESAMPLE_WINDOW)

                plot_percentiles(analysis_df, cid,
                                 directory=individual_dir.replace("<metric>", f"processing_percentiles_{suffix}"))
                plot_rps(analysis_df, cid, directory=individual_dir.replace("<metric>", f"processing_rps_{suffix}"))
                # Boxplot over time for individual
                # plot_boxplot_over_time(df, cid,
                #                       directory=individual_dir.replace("<metric>", f"processing_boxplot_{suffix}"))

            # Combined average if more than one ID
            if len(aggregated_dfs) > 1:
                aligned = pd.concat(aggregated_dfs)
                combined_avg = aligned.groupby(level=0).mean().reset_index()
                combined_avg = combined_avg.set_index("relative_time_seconds")

                combined_dir = os.path.join(OUTPUT_DIR, "summary_plots", "<metric>")

                plot_percentiles_combined(combined_avg, RESAMPLE_WINDOW,
                                          directory=combined_dir.replace("<metric>", f"processing_percentiles_{suffix}"))
                plot_rps_combined(combined_avg, RESAMPLE_WINDOW,
                                  directory=combined_dir.replace("<metric>", f"processing_rps_{suffix}"))
                # Boxplot over time for combined
                # dfs_for_boxplot = [df for df in current_mode_data_map.values()]
                # plot_boxplot_over_time_combined(dfs_for_boxplot, RESAMPLE_WINDOW,
                #                                 directory=combined_dir.replace("<metric>", f"processing_boxplot_{suffix}"))


if __name__ == "__main__":
    main()
