import argparse  # NEW: For argument parsing
import json
import os
import warnings

import matplotlib.pyplot as plt
import pandas as pd

warnings.filterwarnings('ignore')

CSV_COLUMNS = ['timestamp', 'latency']

# --- Configuração de Saída ---
YLIM = False
RPS_YLIMIT = 250
LATENCY_YLIMIT = 250000

# --- Funções de Processamento de Dados ---

def calculate_latency_percentiles(df_run, correlation_id, resample_window):
    """
    Calcula percentis (P50, P95, P99) e contagem total de requisições por janela de tempo
    a partir da latência em milissegundos. Também normaliza o tempo para segundos desde T0.
    """
    df = df_run.copy()

    # 1. Garante que a coluna 'timestamp' está no formato datetime e a define como índice
    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, infer_datetime_format=True)

    # MUDANÇA: Trunca o timestamp para o segundo mais próximo (remove milissegundos)
    df['timestamp'] = df['timestamp'].dt.floor('S')

    df = df.set_index('timestamp')

    # 2. Usa a latência (assumida em milissegundos) como 'duration_ms'
    df['latency'] = pd.to_numeric(df['latency'], errors='coerce')
    df['duration_ms'] = df['latency']

    # 3. Remove linhas com valores inválidos após a conversão
    df = df.dropna(subset=['duration_ms'])

    # 4. Normaliza o tempo: segundos desde T0
    t0 = df.index.min()
    df['relative_time_seconds'] = (df.index - t0).total_seconds()

    # Calcula percentis (quantis) e total de requisições
    percentiles_df = df['duration_ms'].resample(resample_window).agg({
        'P50': lambda x: x.quantile(0.50),
        'P95': lambda x: x.quantile(0.95),
        'P99': lambda x: x.quantile(0.99),
        'Total_Requests': 'count'  # Conta o número de requisições na janela
    })

    # Remove janelas de tempo sem requisições (onde P95 seria NaN)
    percentiles_df.dropna(subset=['P95'], inplace=True)

    # Adiciona correlation_id como uma coluna
    percentiles_df['correlation_id'] = correlation_id

    # Adiciona coluna de tempo relativo (usando o início de cada janela)
    percentiles_df['relative_time_seconds'] = (percentiles_df.index - t0).total_seconds()

    # Retorna o DataFrame agregado de percentis e o DataFrame original com duration_ms (para histograma)
    # Também retorna o tempo relativo para cada requisição individual
    raw_df = df.reset_index()[['timestamp', 'duration_ms', 'relative_time_seconds']]
    return percentiles_df, raw_df


def read_csv_files_into_dataframes(directory, correlation_ids, columns, resample_window):
    aggregated_dfs = []
    raw_duration_dfs = []

    if not os.path.isdir(directory):
        print(f"Erro: Diretório '{directory}' não encontrado. Não é possível processar arquivos CSV.")
        return [], []

    for entry in os.listdir(directory):
        subdir_path = os.path.join(directory, entry)

        if not os.path.isdir(subdir_path):
            continue

        found_cid = None
        for cid in correlation_ids:
            if cid.lower() in entry.lower():
                found_cid = cid
                break

        if not found_cid:
            continue

        csv_path = os.path.join(subdir_path, "k6-results.csv")
        if not os.path.isfile(csv_path):
            print(f"Aviso: Arquivo 'k6-results.csv' não encontrado em '{subdir_path}'.")
            continue

        try:
            df = pd.read_csv(
                csv_path,
                header=None,
                names=columns
            )
            df["correlation_id"] = found_cid

            percentile_df, raw_df = calculate_latency_percentiles(
                df_run=df,
                correlation_id=found_cid,
                resample_window=resample_window
            )

            aggregated_dfs.append(percentile_df)
            raw_duration_dfs.append(raw_df)

        except Exception as e:
            print(f"Erro ao processar o arquivo em '{csv_path}': {e}")

    return aggregated_dfs, raw_duration_dfs


def get_forced_resampled_percentiles_df(raw_df, resample_window):
    """
    Forces alignment of percentiles and request counts to a common time grid for averaging.
    Returns a DataFrame indexed by relative_time_seconds.
    """
    df = raw_df.copy()
    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, infer_datetime_format=True)

    # MUDANÇA: Trunca o timestamp para o segundo mais próximo (remove milissegundos)
    df['timestamp'] = df['timestamp'].dt.floor('S')

    df = df.set_index('timestamp')
    df['latency'] = pd.to_numeric(df['duration_ms'], errors='coerce')
    df = df.dropna(subset=['latency'])
    t0 = df.index.min()

    # Resample and calculate percentiles and request count
    percentiles_df = df['latency'].resample(resample_window).agg({
        'P50': lambda x: x.quantile(0.50),
        'P95': lambda x: x.quantile(0.95),
        'P99': lambda x: x.quantile(0.99),
        'Total_Requests': 'count'
    })
    percentiles_df.dropna(subset=['P95'], inplace=True)
    percentiles_df['relative_time_seconds'] = (percentiles_df.index - t0).total_seconds()
    return percentiles_df.set_index('relative_time_seconds')


# --- Funções de Plotagem (Plotagem de Latência) ---

def plot_percentiles(percentiles_df, name, directory='.'):
    """Gera o gráfico de Percentis (P50, P95, P99) e salva como PNG."""
    filename = f"{name}.png"

    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(14, 7))

    # Usa o tempo relativo para o eixo X
    plt.plot(percentiles_df['relative_time_seconds'], percentiles_df['P99'], label='Latency p99',
             color='orange', linestyle='--')
    plt.plot(percentiles_df['relative_time_seconds'], percentiles_df['P95'], label='Latency p95',
             color='red')
    plt.plot(percentiles_df['relative_time_seconds'], percentiles_df['P50'], label='Latency p50',
             color='blue')

    plt.title(f'Requests latency percentiles')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('Duration (in milliseconds)')
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)

    plt.savefig(full_path)
    plt.close()


def plot_rps(percentiles_df, name, directory='.'):
    """Gera o gráfico de Requisições por Segundo (RPS/Throughput) e salva como PNG."""
    filename = f"{name}.png"

    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(14, 4))

    # Calcula o RPS (Requests per Second) dividindo a contagem pelo tamanho da janela (em segundos)
    # Primeiro, determinamos a duração da janela em segundos.
    window_seconds = pd.Timedelta(RESAMPLE_WINDOW).total_seconds()

    # Se window_seconds for 0 (o que pode acontecer se ENABLE_RESAMPLING=False), usamos 1 para evitar divisão por zero
    if window_seconds == 0:
        window_seconds = 1  # Para o cálculo de RPS em um único ponto (throughput instantâneo não é ideal)

    rps = percentiles_df['Total_Requests'] / window_seconds

    # Usa o tempo relativo para o eixo X
    plt.plot(percentiles_df['relative_time_seconds'], rps, label='Requisições por Segundo (RPS)', color='purple')
    plt.title(f'Requests throughput per second')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('RPS')
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)

    plt.savefig(full_path)
    plt.close()


def plot_histogram_individual(raw_df, cid, directory='.'):
    """Gera o histograma da distribuição da duração das requisições para um único correlation_id."""
    filename = f"{cid}.png"

    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    plt.figure(figsize=(14, 6))
    raw_df['duration_ms'].plot(kind='hist', bins=50, edgecolor='black', color='teal', alpha=0.7)
    plt.title(f'Distribuição da Duração das Requisições (Histograma) - {cid}')
    plt.xlabel("Duration (in milliseconds)")
    plt.ylabel('Frequência (Contagem de Requisições)')
    plt.grid(axis='y', alpha=0.7)
    plt.tight_layout()
    plt.savefig(full_path)
    plt.close()


def plot_percentiles_combined(percentiles_df, name, directory='.'):
    """Plots combined average percentiles."""
    filename = f"{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)
    plt.figure(figsize=(14, 7))
    plt.plot(percentiles_df['P99'], label='Latency p99', color='orange', linestyle='--')
    plt.plot(percentiles_df['P95'], label='Latency p95', color='red')
    plt.plot(percentiles_df['P50'], label='Latency p50', color='blue')
    plt.title('Requests latency percentiles')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('Duration (in milliseconds)')
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(full_path)
    plt.close()


def plot_rps_combined(percentiles_df, name, directory='.'):
    """Plots combined average RPS."""
    filename = f"{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)
    plt.figure(figsize=(14, 4))
    window_seconds = pd.Timedelta(RESAMPLE_WINDOW).total_seconds()
    if window_seconds == 0:
        window_seconds = 1
    rps = percentiles_df['Total_Requests'] / window_seconds
    plt.plot(percentiles_df.index, rps, label='RPS Médio', color='purple')
    plt.title(f'Requests throughput per second')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('RPS')
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, RPS_YLIMIT)
    plt.savefig(full_path)
    plt.close()


def plot_histogram_combined(raw_dfs, name, directory='.'):
    """Gera o histograma combinado da duração das requisições de todos correlation_ids."""
    filename = f"{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)
    combined_df = pd.concat(raw_dfs)
    plt.figure(figsize=(14, 6))
    combined_df['duration_ms'].plot(kind='hist', bins=50, edgecolor='black', color='teal', alpha=0.7)
    plt.title(f'Distribuição da Duração das Requisições (Histograma Combinado) - {name}')
    plt.xlabel("Duration (in milliseconds)")
    plt.ylabel('Frequência (Contagem de Requisições)')
    plt.grid(axis='y', alpha=0.7)
    plt.tight_layout()
    plt.savefig(full_path)
    plt.close()


def plot_boxplot_over_time(raw_df, name, resample_window, directory='.'):
    """
    Plots boxplots of latency over time windows for an individual run.
    """
    filename = f"{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    df = raw_df.copy()
    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, infer_datetime_format=True)
    df['timestamp'] = df['timestamp'].dt.floor('S')
    df = df.set_index('timestamp')
    t0 = df.index.min()
    # Group by window
    grouped = df['duration_ms'].groupby(pd.Grouper(freq=resample_window))
    # Prepare data for boxplot
    data = [group.dropna().values for _, group in grouped if not group.dropna().empty]
    times = [(idx - t0).total_seconds() for idx, group in grouped if not group.dropna().empty]

    plt.figure(figsize=(14, 7))
    plt.boxplot(data, positions=times, widths=0.8*pd.Timedelta(resample_window).total_seconds(), showfliers=False)
    plt.title(f'Latency Boxplot Over Time')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('Duration (in milliseconds)')
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(full_path)
    plt.close()


def plot_boxplot_over_time_combined(raw_dfs, resample_window, name, directory='.'):
    """
    Plots boxplots of latency over time windows for combined runs.
    """
    filename = f"{name}.png"
    os.makedirs(directory, exist_ok=True)
    full_path = os.path.join(directory, filename)

    # Concatenate all raw_dfs
    combined_df = pd.concat(raw_dfs)
    combined_df['timestamp'] = pd.to_datetime(combined_df['timestamp'], utc=True, infer_datetime_format=True)
    combined_df['timestamp'] = combined_df['timestamp'].dt.floor('S')
    combined_df = combined_df.set_index('timestamp')
    t0 = combined_df.index.min()
    grouped = combined_df['duration_ms'].groupby(pd.Grouper(freq=resample_window))
    data = [group.dropna().values for _, group in grouped if not group.dropna().empty]
    times = [(idx - t0).total_seconds() for idx, group in grouped if not group.dropna().empty]

    plt.figure(figsize=(14, 7))
    plt.boxplot(data, positions=times, widths=0.8*pd.Timedelta(resample_window).total_seconds(), showfliers=False)
    plt.title(f'Latency Boxplot Over Time (Combined)')
    plt.xlabel("Time elapsed (in seconds from T0)")
    plt.ylabel('Duration (in milliseconds)')
    plt.grid(True)
    plt.tight_layout()
    if YLIM:
        plt.ylim(0, LATENCY_YLIMIT)
    plt.savefig(full_path)
    plt.close()


# --- Execução Principal (Usa Dados CSV) ---

def parse_args():
    parser = argparse.ArgumentParser(description="Latency analysis script")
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

for RESAMPLE_WINDOW in windows:
    # Esta função lê, converte para MS, e calcula percentis e dados crus
    aggregated_dfs, raw_duration_dfs = read_csv_files_into_dataframes(
        directory=OUTPUT_DIR + "/raw_data",
        correlation_ids=CORRELATION_IDS,
        columns=CSV_COLUMNS,
        resample_window=RESAMPLE_WINDOW
    )

    # --- Execução da Análise e Plotagem ---

    if aggregated_dfs:
        # 1. Plotar cada arquivo individualmente (Percentis, RPS e Histograma)
        for percentile_df, raw_df in zip(aggregated_dfs, raw_duration_dfs):
            cid = percentile_df['correlation_id'].iloc[0]

            # Determina o diretório de saída para o ID de correlação individual
            individual_output_dir = os.path.join(OUTPUT_DIR, "raw_runs_plots", "<metric>", RESAMPLE_WINDOW)

            # Gera gráficos de percentis e RPS
            plot_percentiles(percentile_df, cid, directory=individual_output_dir.replace("<metric>", "requests_percentiles"))
            plot_rps(percentile_df, cid, directory=individual_output_dir.replace("<metric>", "requests_rps"))
            # Gera boxplot individual
            # plot_boxplot_over_time(raw_df, cid, RESAMPLE_WINDOW, directory=individual_output_dir.replace("<metric>", "requests_boxplot"))
            # Gera histograma individual
            # plot_histogram_individual(raw_df, cid + f"_{RESAMPLE_WINDOW}", directory=individual_output_dir)

        # --- Combined Average Percentiles and RPS ---
        if len(aggregated_dfs) > 1:
            aligned_percentiles_dfs = []
            for raw_df in raw_duration_dfs:
                df_aligned = get_forced_resampled_percentiles_df(raw_df, RESAMPLE_WINDOW)
                aligned_percentiles_dfs.append(df_aligned)
            combined_aligned_df = pd.concat(aligned_percentiles_dfs)
            combined_average_df = combined_aligned_df.groupby(level=0).mean().reset_index()
            combined_average_df = combined_average_df.set_index('relative_time_seconds')
            combined_output_dir = os.path.join(OUTPUT_DIR, "summary_plots", "<metric>")
            combined_name = f"Combined_Average_Profile_Window_{RESAMPLE_WINDOW}"
            plot_percentiles_combined(combined_average_df, RESAMPLE_WINDOW, directory=combined_output_dir.replace("<metric>", "requests_percentiles"))
            plot_rps_combined(combined_average_df, RESAMPLE_WINDOW, directory=combined_output_dir.replace("<metric>", "requests_rps"))
            # Novo: Boxplot combinado
            # plot_boxplot_over_time_combined(raw_duration_dfs, RESAMPLE_WINDOW, combined_name, directory=combined_output_dir.replace("<metric>", "requests_boxplot"))
            # Novo: Histograma combinado
            # plot_histogram_combined(raw_duration_dfs, combined_name, directory=combined_output_dir)
