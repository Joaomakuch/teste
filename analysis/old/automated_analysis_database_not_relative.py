import psycopg2
import pandas as pd
import matplotlib.pyplot as plt
import warnings
import os
import datetime # NEW: Import datetime for handling dates/times in plots

# Suppress warnings that often occur with matplotlib/pandas version mismatches
warnings.filterwarnings('ignore')

# --- Configuration Constants ---
# CORRELATION_IDS = ['c865c1c3-e5a2-40ce-9da3-89dcfc7c4128', '53e93403-1432-40f5-9094-380afbbafeae', 'f2d9dc8c-2233-4d9b-8d5f-883312026ad7'] # Baremetal
# CORRELATION_IDS = ['da6ee22c-fbfe-4d54-97b1-d7c199226f25', '0c223753-9077-44da-a4e7-bc650d49e69a', '58c58bc5-bcbe-4dfe-8d3e-d730581f30aa'] # Cloud
CORRELATION_IDS = ['d9ebac16-5e47-4ae3-a261-867c14662412', '14021180-6488-4025-b75f-dea47f69c8f7', 'b1f29b2f-94b8-4f5e-bd76-721b08bea779'] # Baremetal 2

# Set to the column name for grouping (e.g., 'host', 'stats_origin').
# Set to None to plot all data as a single line.
# GROUP_BY_COLUMN = None
GROUP_BY_COLUMN = 'host'

# --- Resampling Configuration ---
# Set to False to use raw data for individual/combined plots (unless averaging is forced)
ENABLE_RESAMPLING = False
# Resampling window, e.g., '1s', '5s', '10s'. This is also used for the combined average profile.
RESAMPLE_WINDOW = '5s'

# --- Output Configuration ---
OUTPUT_DIR = 'results_real_time' # CHANGED: Output directory to reflect real time

# --- Database Connection ---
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

# Read all data into a raw DataFrame
database_df_raw = pd.read_sql(query, conn)

# Close the database connection
conn.close()


def normalize_and_resample(df_run, correlation_id, group_by_col, enable_resampling, resample_window):
    """
    Applies conditional resampling/aggregation to a single correlation run's DataFrame.
    The T0 normalization (relative time) logic has been REMOVED.
    """
    df = df_run.copy()

    print(f"\nProcessing run: {correlation_id}")

    # 1. Ensure the timestamp column is in datetime format (redundant but kept for robustness)
    df['timestamp'] = pd.to_datetime(df['timestamp'])

    # 2. T0 is no longer needed for 'relative time' calculation
    t0_initial_epoch = df['epoch'].min() # Kept only for the log message below

    # 3. Resampling Implementation
    if enable_resampling:
        print(f"  Resampling data to window: {resample_window}...")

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

        # The index must be datetime for resampling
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
        print("  Resampling complete.")

    # 4. REMOVED: df['relative_time_seconds'] calculation

    # NEW: Create a real datetime column for plotting the x-axis
    df['real_datetime'] = pd.to_datetime(df['epoch'], unit='ms')

    t0_datetime = pd.to_datetime(t0_initial_epoch, unit='ms')
    print(f"  First recorded time: {t0_datetime}")

    return df


def get_forced_resampled_df(df_run, resample_window):
    """
    Forces resampling/aggregation to a common time grid, specifically for profile averaging.
    The output index is now the 'real_datetime' instead of relative time.
    """
    df = df_run.copy()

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
    # Resampling now directly aligns data on the time index
    resampled_df = df_indexed.resample(resample_window).agg(agg_dict).dropna()

    # 4. Create the real datetime column and set it as the index
    resampled_df['real_datetime'] = pd.to_datetime(resampled_df['epoch'], unit='ms')

    # We use the real datetime as the index for the final mean calculation
    return resampled_df.set_index('real_datetime')


# --- Plotting Functions Reusable for Individual and Combined DataFrames ---

def plot(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
    """Auxiliary function to plot all three metrics."""
    # Matplotlib needs to be prepared to handle datetime objects on the x-axis
    # This is handled automatically by pandas/matplotlib integration, but we set the axis explicitly.
    plot_cpu(df, name, group_by, directory)
    plot_memory(df, name, group_by, directory)
    plot_current_requests(df, name, group_by, directory)


def plot_cpu(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
    """Generates a CPU usage plot using REAL time and saves it as a PNG file, with optional grouping."""
    filename = f"cpu_plot_{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(12, 6))

    is_grouped = group_by and group_by in df.columns
    x_axis_column = "real_datetime" # CHANGED: Use the new real datetime column

    if is_grouped:
        for group_label, data in df.groupby(group_by):
            plt.plot(data[x_axis_column], data["cpu_percent"], label=f"{group_by}: {group_label}")
        title_suffix = f"Grouped by '{group_by}'"
    else:
        label = "CPU %"
        if name.startswith("Combined_Average"):
            label = "Average CPU %"
        plt.plot(df[x_axis_column], df["cpu_percent"], label=label)
        title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

    plt.title(f"CPU % Over Real Time - {title_suffix} ({name})")
    plt.xlabel("Time (Real Clock)") # CHANGED: Updated x-axis label
    plt.ylabel("CPU %")
    plt.legend()
    plt.grid(True, linestyle='--', alpha=0.6)

    # NEW: Adjust x-axis for better datetime visibility (rotation)
    plt.gcf().autofmt_xdate()

    plt.savefig(full_path)
    plt.close()
    print(f"CPU plot saved to {full_path}")


def plot_memory(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
    """Generates a Memory usage plot using REAL time and saves it as a PNG file, with optional grouping."""
    filename = f"memory_plot_{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(12, 6))

    is_grouped = group_by and group_by in df.columns
    x_axis_column = "real_datetime" # CHANGED: Use the new real datetime column

    if is_grouped:
        for group_label, data in df.groupby(group_by):
            plt.plot(data[x_axis_column], data["mem_percent"], label=f"{group_by}: {group_label}")
        title_suffix = f"Grouped by '{group_by}'"
    else:
        label = "Memory %"
        if name.startswith("Combined_Average"):
            label = "Average Memory %"
        plt.plot(df[x_axis_column], df["mem_percent"], label=label)
        title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

    plt.title(f"Memory % Over Real Time - {title_suffix} ({name})")
    plt.xlabel("Time (Real Clock)") # CHANGED: Updated x-axis label
    plt.ylabel("Memory %")
    plt.legend()
    plt.grid(True, linestyle='--', alpha=0.6)

    # NEW: Adjust x-axis for better datetime visibility (rotation)
    plt.gcf().autofmt_xdate()

    plt.savefig(full_path)
    plt.close()
    print(f"Memory plot saved to {full_path}")


def plot_current_requests(df, name, group_by=GROUP_BY_COLUMN, directory='.'):
    """Generates a plot of current requests over REAL time and saves it as a PNG file, with optional grouping."""
    filename = f"current_requests_plot_{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(12, 6))

    is_grouped = group_by and group_by in df.columns
    x_axis_column = "real_datetime" # CHANGED: Use the new real datetime column

    if is_grouped:
        for group_label, data in df.groupby(group_by):
            plt.plot(data[x_axis_column], data["current_requests"],
                     label=f"{group_by}: {group_label}",
                     marker='.',
                     linestyle='-',
                     linewidth=2,
                     markersize=5)
        title_suffix = f"Grouped by '{group_by}'"
    else:
        label = "Current Requests"
        if name.startswith("Combined_Average"):
            label = "Average Current Requests"
        plt.plot(df[x_axis_column], df["current_requests"],
                 label=label,
                 marker='.',
                 linestyle='-',
                 linewidth=2,
                 markersize=5)
        title_suffix = "All Data Combined" if group_by is not None else "Average Profile"

    plt.title(f"Current Requests Over Real Time - {title_suffix} ({name})")
    plt.xlabel("Time (Real Clock)") # CHANGED: Updated x-axis label
    plt.ylabel("Number of Current Requests")
    plt.legend()
    plt.grid(True, linestyle='--', alpha=0.6)

    # Ensure y-axis starts at 0 for request counts
    plt.ylim(ymin=0)

    # NEW: Adjust x-axis for better datetime visibility (rotation)
    plt.gcf().autofmt_xdate()

    plt.savefig(full_path)
    plt.close()
    print(f"Current Requests plot saved to {full_path}")


# --- Main Analysis Execution ---

processed_dfs = []
unique_correlation_ids = database_df_raw['correlation_id'].unique()

# 1. Process and Plot Each Individual Correlation ID (respects ENABLE_RESAMPLING)
for cid in unique_correlation_ids:
    df_run = database_df_raw[database_df_raw['correlation_id'] == cid].copy()

    # Process the data (conditional resampling and real_datetime creation)
    processed_df = normalize_and_resample(
        df_run,
        cid,
        GROUP_BY_COLUMN,
        ENABLE_RESAMPLING,
        RESAMPLE_WINDOW
    )

    # Store the processed DF for combined analysis later
    processed_dfs.append(processed_df)

    # Determine the output directory for the individual correlation ID
    individual_output_dir = os.path.join(OUTPUT_DIR, cid)

    # Generate plots for the individual run
    plot(processed_df, cid, directory=individual_output_dir)

# 2. Combine and Plot if Multiple Correlation IDs Exist
if len(unique_correlation_ids) > 1:
    print("\n--- Generating Combined Plot for All Runs (Overlayed) ---")

    # Concatenate all processed DataFrames
    combined_df = pd.concat(processed_dfs)

    # Use 'correlation_id' as the grouping column for the combined plot
    combined_name = "Combined_Runs_Overlay"

    # Define the output directory for combined results
    combined_output_dir = os.path.join(OUTPUT_DIR, 'combined')

    plot(combined_df, combined_name, group_by='correlation_id', directory=combined_output_dir)

    print("\nOverlayed plots saved successfully.")

    # 3. Combined Average Plot (FORCED RESAMPLING/ALIGNMENT)
    print("\n--- Calculating and Plotting Combined AVERAGE Profile (Forced Alignment) ---")

    aligned_dfs = []

    # Get the forced resampled DF for each individual run
    for cid in unique_correlation_ids:
        df_run = database_df_raw[database_df_raw['correlation_id'] == cid].copy()
        print(f"  Aligning and resampling run {cid} to {RESAMPLE_WINDOW}...")
        df_aligned = get_forced_resampled_df(df_run, RESAMPLE_WINDOW)
        aligned_dfs.append(df_aligned)

    # Concatenate all aligned DFs. The index is now the 'real_datetime'
    combined_aligned_df = pd.concat(aligned_dfs)

    # Calculate the mean across all correlation IDs for the same real_datetime index
    # NOTE: Averaging is now performed across the REAL-TIME index. This is a change in the
    # averaging mechanism compared to the relative-time averaging.
    combined_average_df_indexed = combined_aligned_df.groupby(level=0).mean()

    # Convert the index (datetime) back to a column, and the epoch (mean of epochs)
    # is preserved which is the key for the real datetime axis.
    combined_average_df = combined_average_df_indexed.reset_index()

    # Rename the index column back to 'real_datetime'
    combined_average_df.rename(columns={'real_datetime': 'real_datetime'}, inplace=True)

    # Plot the average DF, explicitly setting group_by=None
    combined_average_name = f"Combined_Average_Profile_Window_{RESAMPLE_WINDOW}_RealTime"

    plot(combined_average_df, combined_average_name, group_by=None,
         directory=combined_output_dir)

    print("\nCombined Average plots saved successfully.")

else:
    print("\nOnly one correlation ID provided. Combined plots skipped.")