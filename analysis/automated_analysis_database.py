import argparse  # NEW: For argument parsing
import json
import os
import warnings

import matplotlib.pyplot as plt
import pandas as pd
import psycopg2

# Suppress warnings that often occur with matplotlib/pandas version mismatches
warnings.filterwarnings('ignore')

# --- Configuration Constants ---
# Set to the column name for grouping (e.g., 'host', 'stats_origin').
# Set to None to plot all data as a single line.
GROUP_BY_COLUMN = None
# GROUP_BY_COLUMN = 'host'

# --- Output Configuration ---
YLIM = False
CURRENT_REQUESTS_YLIMIT = 2500

# --- Argument Parsing ---

def parse_args():
    parser = argparse.ArgumentParser(description="Database analysis script")
    parser.add_argument('--dir', type=str, required=True)
    return parser.parse_args()


args = parse_args()
windows = ["1s", "5s", "10s"]
metadata_path = os.path.join(args.dir, "metadata.json")
with open(metadata_path, "r", encoding="utf-8") as f:
    metadata = json.load(f)

CORRELATION_IDS = metadata.get("correlation_ids", [])
ENV = metadata.get("environment")
OUTPUT_DIR = args.dir

print(f"Using correlation IDs: {CORRELATION_IDS}")

conn = psycopg2.connect(
    host="postgres.marcos-travasso.dev.br",
    port=5435,
    dbname="postgres",
    user="tcc_readonly_user",
    password="Umbrella-Crop4-Prompter"
)

# --- SQL Query ---
# Prepare the list of IDs for the SQL IN clause
id_list_str = ', '.join([f"'{cid}'" for cid in CORRELATION_IDS])

# The query now fetches all relevant data for the list of IDs
query = f"""
SELECT *
FROM tcc_stats
where correlation_id IN ({id_list_str})
ORDER BY epoch;
"""

# Read all data into a raw DataFrame once
database_df_raw = pd.read_sql(query, conn)

conn.close()

for RESAMPLE_WINDOW in windows:
    def normalize_and_resample(df_run, group_by_col, resample_window):
        """
        Applies T0 normalization (relative time) and conditional resampling/aggregation
        to a single correlation run's DataFrame based on configuration flags.
        """
        df = df_run.copy()

        # 1. Ensure the timestamp column is in datetime format
        df['timestamp'] = pd.to_datetime(df['timestamp'])

        # 2. Get the initial T0 (minimum epoch) for this specific run
        t0_initial_epoch = df['epoch'].min()

        # 3. Resampling Implementation
        # 3a. Define aggregation methods for resampling
        agg_dict = {
            'cpu_percent': 'mean',
            'mem_percent': 'mean',
            'current_requests': 'mean',
            'epoch': 'mean',
            'timestamp': 'first',
            'correlation_id': 'first',  # Keep the correlation ID
            group_by_col: 'first' if group_by_col else None  # Keep the group label
        }

        agg_dict = {k: v for k, v in agg_dict.items() if v is not None}

        df_indexed = df.set_index(pd.to_datetime(df['epoch'], unit='ms'))
        resampled_data = []

        group_cols = [group_by_col] if group_by_col and group_by_col in df.columns else []

        if group_cols:
            for group_label, group_data in df_indexed.groupby(group_cols):
                resampled_group = group_data.resample(resample_window).agg(agg_dict).dropna()
                # Ensure the label column is preserved
                if group_by_col:
                    group_value = group_label if isinstance(group_label, str) else group_label[0]
                    resampled_group[group_by_col] = group_value
                resampled_data.append(resampled_group)
        else:
            # Resample all data as one stream
            resampled_df = df_indexed.resample(resample_window).agg(agg_dict).dropna()
            resampled_data.append(resampled_df)

        df = pd.concat(resampled_data).reset_index(drop=True)

        # 4. Calculate relative time using the T0 for this run
        df['relative_time_seconds'] = (df['epoch'] - t0_initial_epoch) / 1000.0

        return df


    def get_forced_resampled_df(df_run, resample_window):
        """
        Forces T0 normalization and resampling/aggregation to a common time grid,
        ignoring GROUP_BY_COLUMN, specifically for profile averaging.
        Returns a DataFrame where the index is the relative time (seconds).
        """
        df = df_run.copy()

        # T0
        t0_initial_epoch = df['epoch'].min()

        # 1. Prepare for Resampling (Convert epoch to DateTime Index)
        df_indexed = df.set_index(pd.to_datetime(df['epoch'], unit='ms'))

        # 2. Define aggregation methods (ONLY numeric metrics and epoch needed for averaging)
        agg_dict = {
            'cpu_percent': 'mean',
            'mem_percent': 'mean',
            'current_requests': 'mean',
            'epoch': 'mean',
        }

        # 3. Resample all data as one stream
        resampled_df = df_indexed.resample(resample_window).agg(agg_dict).dropna()

        # 4. Calculate relative time and set it as the index
        resampled_df['relative_time_seconds'] = (resampled_df['epoch'] - t0_initial_epoch) / 1000.0

        # We use the relative time as the index for the final mean calculation
        return resampled_df.set_index('relative_time_seconds')


    # --- Plotting Functions Reusable for Individual and Combined DataFrames ---

    def plot(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
        """Auxiliary function to plot all three metrics."""
        plot_cpu(df, name, group_by, directory.replace("<metric>", "cpu_usage"))
        plot_memory(df, name, group_by, directory.replace("<metric>", "memory_usage"))
        plot_current_requests(df, name, group_by, directory.replace("<metric>", "simultaneous_requests"))


    def plot_cpu(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
        """Generates a CPU usage plot using relative time and saves it as a PNG file, with optional grouping."""
        filename = f"{name}.png" if not name.startswith("Combined_Average") else f"{RESAMPLE_WINDOW}.png"

        # NEW: Create the directory if it does not exist
        os.makedirs(directory, exist_ok=True)
        full_path = os.path.join(directory, filename)

        plt.figure(figsize=(12, 6))

        # Determine if grouping is active
        is_grouped = group_by and group_by in df.columns

        if is_grouped:
            # Group and plot multiple lines
            for group_label, data in df.groupby(group_by):
                plt.plot(data["relative_time_seconds"], data["cpu_percent"], label=f"{group_by}: {group_label}")
            title_suffix = f"Grouped by '{group_by}'"
        else:
            # Plot all data as a single line, use the metric name or a generic label
            label = "CPU %"
            if name.startswith("Combined_Average"):
                label = "Average CPU %"  # Specific label for the average plot
            plt.plot(df["relative_time_seconds"], df["cpu_percent"], label=label)
            title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

        plt.title(f"CPU usage")
        plt.xlabel("Time elapsed (in seconds from T0)")
        plt.ylabel("CPU %")
        plt.legend()
        plt.grid(True, linestyle='--', alpha=0.6)
        plt.ylim(0, 100)

        # Save the figure to the specified path
        plt.savefig(full_path)
        plt.close()  # Close figure to free memory


    def plot_memory(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
        """Generates a Memory usage plot using relative time and saves it as a PNG file, with optional grouping."""
        filename = f"{name}.png" if not name.startswith("Combined_Average") else f"{RESAMPLE_WINDOW}.png"

        # NEW: Create the directory if it does not exist
        os.makedirs(directory, exist_ok=True)
        full_path = os.path.join(directory, filename)

        plt.figure(figsize=(12, 6))

        # Determine if grouping is active
        is_grouped = group_by and group_by in df.columns

        if is_grouped:
            # Group and plot multiple lines
            for group_label, data in df.groupby(group_by):
                plt.plot(data["relative_time_seconds"], data["mem_percent"], label=f"{group_by}: {group_label}")
            title_suffix = f"Grouped by '{group_by}'"
        else:
            # Plot all data as a single line, use the metric name or a generic label
            label = "Memory %"
            if name.startswith("Combined_Average"):
                label = "Average Memory %"  # Specific label for the average plot
            plt.plot(df["relative_time_seconds"], df["mem_percent"], label=label)
            title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

        plt.title(f"Memory usage")
        plt.xlabel("Time elapsed (in seconds from T0)")
        plt.ylabel("Memory %")
        plt.legend()
        plt.grid(True, linestyle='--', alpha=0.6)
        plt.ylim(0, 100)

        # Save the figure to the specified path
        plt.savefig(full_path)
        plt.close()  # Close figure to free memory


    def plot_current_requests(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
        """Generates a plot of current requests over relative time and saves it as a PNG file, with optional grouping."""
        filename = f"{name}.png" if not name.startswith("Combined_Average") else f"{RESAMPLE_WINDOW}.png"

        # NEW: Create the directory if it does not exist
        os.makedirs(directory, exist_ok=True)
        full_path = os.path.join(directory, filename)

        plt.figure(figsize=(12, 6))

        # Determine if grouping is active
        is_grouped = group_by and group_by in df.columns

        if is_grouped:
            # Group and plot multiple lines
            for group_label, data in df.groupby(group_by):
                plt.plot(data["relative_time_seconds"], data["current_requests"],
                         label=f"{group_by}: {group_label}",
                         marker='.',
                         linestyle='-',
                         linewidth=2,
                         markersize=5)
            title_suffix = f"Grouped by '{group_by}'"
        else:
            # Plot all data as a single line, use the metric name or a generic label
            label = "Current Requests"
            if name.startswith("Combined_Average"):
                label = "Average Current Requests"  # Specific label for the average plot
            plt.plot(df["relative_time_seconds"], df["current_requests"],
                     label=label,
                     marker='.',
                     linestyle='-',
                     linewidth=2,
                     markersize=5)
            title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

        plt.title(f"Simultaneous requests")
        plt.xlabel("Time elapsed (in seconds from T0)")
        plt.ylabel("Number of requests")
        plt.legend()
        plt.grid(True, linestyle='--', alpha=0.6)

        # Ensure y-axis starts at 0 for request counts
        if YLIM:
            plt.ylim(0, CURRENT_REQUESTS_YLIMIT)

        # Save the figure to the specified path
        plt.savefig(full_path)
        plt.close()  # Close figure to free memory


    # --- Main Analysis Execution ---

    processed_dfs = []
    unique_correlation_ids = database_df_raw['correlation_id'].unique()

    for cid in unique_correlation_ids:
        df_run = database_df_raw[database_df_raw['correlation_id'] == cid].copy()

        # Process the data (T0 normalization and conditional resampling)
        processed_df = normalize_and_resample(
            df_run,
            GROUP_BY_COLUMN,
            RESAMPLE_WINDOW
        )

        # Store the processed DF for combined analysis later
        processed_dfs.append(processed_df)

        # NEW: Determine the output directory for the individual correlation ID
        individual_output_dir = os.path.join(OUTPUT_DIR, "raw_runs_plots", "<metric>", RESAMPLE_WINDOW)

        # Generate plots for the individual run
        plot(processed_df, cid, directory=individual_output_dir)

    # 2. Combine and Plot if Multiple Correlation IDs Exist
    if len(unique_correlation_ids) > 1:
        # Concatenate all processed DataFrames
        combined_df = pd.concat(processed_dfs)

        # Use 'correlation_id' as the grouping column for the combined plot
        combined_name = f"overlay_{RESAMPLE_WINDOW}"

        # NEW: Define the output directory for combined results
        combined_output_dir = os.path.join(OUTPUT_DIR, "summary_plots", "<metric>")

        plot(combined_df, combined_name, group_by='correlation_id', directory=combined_output_dir)

        # 3. Combined Average Plot (FORCED RESAMPLING/ALIGNMENT)

        aligned_dfs = []

        # Get the forced resampled DF for each individual run
        for cid in unique_correlation_ids:
            df_run = database_df_raw[database_df_raw['correlation_id'] == cid].copy()
            df_aligned = get_forced_resampled_df(df_run, RESAMPLE_WINDOW)
            aligned_dfs.append(df_aligned)

        # Concatenate all aligned DFs and calculate the mean for each metric at each time index
        combined_aligned_df = pd.concat(aligned_dfs)

        # Calculate the mean across all correlation IDs for the same relative_time_seconds (index)
        combined_average_df = combined_aligned_df.groupby(level=0).mean().reset_index()

        # Rename the index column back to 'relative_time_seconds'
        combined_average_df.rename(columns={'index': 'relative_time_seconds'}, inplace=True)

        # Plot the average DF, explicitly setting group_by=None
        combined_average_name = f"Combined_Average_Profile_Window_{RESAMPLE_WINDOW}"

        plot(combined_average_df, combined_average_name, group_by=None, directory=combined_output_dir)  # Use combined_output_dir
