import pandas as pd
import matplotlib.pyplot as plt

# Load CSV
df = pd.read_csv("2025-08-18T21:05:51.csv", parse_dates=["timestamp"])

# Basic stats
print(df.describe(include="all"))

# Memory usage over time
plt.figure(figsize=(10, 5))
plt.plot(df["timestamp"], df["used_mem_bytes"], label="Used Memory (bytes)")
plt.plot(df["timestamp"], df["free_mem_bytes"], label="Free Memory (bytes)")
plt.legend()
plt.title("Memory Usage Over Time")
plt.xlabel("Time")
plt.ylabel("Bytes")
plt.xticks(rotation=45)
plt.tight_layout()
plt.show()

# CPU usage over time
plt.figure(figsize=(10, 5))
plt.plot(df["timestamp"], df["cpu_percent"], label="CPU %", color="orange")
plt.title("CPU Usage Over Time")
plt.xlabel("Time")
plt.ylabel("CPU %")
plt.xticks(rotation=45)
plt.legend()
plt.tight_layout()
plt.show()

# Correlation matrix
print("\nCorrelation matrix:")
print(df.corr(numeric_only=True))
