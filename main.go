package main

import (
	"bytes"
	"fmt"
	"github.com/goccy/go-json"
	"github.com/google/uuid"
	"github.com/shirou/gopsutil/v4/cpu"
	"github.com/shirou/gopsutil/v4/mem"
	"log"
	"math"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var correlationID, hostName, executionId string

var requestCount = atomic.Uint64{}
var currentRequests = atomic.Int64{}

var startedAt time.Time

// RequestLog represents the structure for execution timing
type RequestLog struct {
	StartTime    time.Time `json:"start_time"`
	EndTime      time.Time `json:"end_time"`
	ElapsedMs    int64     `json:"elapsed_ms"`
	StartTimeStr string    `json:"start_time_str"`
	EndTimeStr   string    `json:"end_time_str"`
	StartEpochMs int64     `json:"start_epoch_ms"`
	EndEpochMs   int64     `json:"end_epoch_ms"`
}

// Global channel to handle request info asynchronously and safely
var requestLogChan = make(chan RequestLog, 250000)

var httpClient = &http.Client{
	Timeout: 15 * time.Second,
	Transport: &http.Transport{
		MaxIdleConns:          20000,
		MaxIdleConnsPerHost:   20000,
		MaxConnsPerHost:       20000, // Go 1.11+
		IdleConnTimeout:       120 * time.Second,
		TLSHandshakeTimeout:   10 * time.Second,
		ExpectContinueTimeout: 1 * time.Second,
	},
}

func healthHandler(w http.ResponseWriter, r *http.Request) {
	w.WriteHeader(http.StatusOK)
	w.Write([]byte("{\"status\": \"UP\"}"))
}

func sudokuHandler(w http.ResponseWriter, r *http.Request) {
	ttk := r.URL.Query().Get("ttk")
	if ttk == "" {
		ttk = "150"
	}

	received := time.Now()
	ttkInt, _ := strconv.Atoi(ttk)
	time.AfterFunc(time.Duration(ttkInt)*time.Millisecond, func() {
		log.Printf("Simulated failure after %dms\n", ttkInt)
		os.Exit(1)
	})

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(struct {
		ReceivedAt string `json:"received_at"`
		KillAt     string `json:"kill_at"`
		StartedAt  string `json:"started_at"`
	}{
		ReceivedAt: received.Format(time.RFC3339Nano),
		KillAt:     received.Add(time.Duration(ttkInt) * time.Millisecond).Format(time.RFC3339Nano),
		StartedAt:  startedAt.Format(time.RFC3339Nano),
	})
}

// isPrime checks if a number is prime
func isPrime(n int) bool {
	if n <= 1 {
		return false
	}
	if n <= 3 {
		return true
	}
	if n%2 == 0 || n%3 == 0 {
		return false
	}

	limit := int(math.Sqrt(float64(n)))
	for i := 5; i <= limit; i += 6 {
		if n%i == 0 || n%(i+2) == 0 {
			return false
		}
	}
	return true
}

// findPrimes finds all prime numbers up to limit
func findPrimes(limit int, byAmount, limitIsTotal bool) int {
	var primes []int
	var primesCount int

	if limitIsTotal {
		for i := 2; len(primes) != limit && primesCount < limit; i++ {
			if isPrime(i) {
				if byAmount {
					primesCount++
				} else {
					primes = append(primes, i)
				}
			}
		}
	} else {
		for i := 2; i <= limit && primesCount < limit; i++ {
			if isPrime(i) {
				if byAmount {
					primesCount++
				} else {
					primes = append(primes, i)
				}
			}
		}
	}

	if byAmount {
		return primesCount
	} else {
		return len(primes)
	}
}

type BenchmarkResult struct {
	Duration     float64 `json:"duration_seconds"`
	Intensity    int     `json:"intensity"`
	ByAmount     bool    `json:"by_amount"`
	LimitIsTotal bool    `json:"limit_is_total"`
	PrimesFound  int     `json:"primes_found"`
	Host         string  `json:"host"`
}

// pushRequestInfo now pushes data to a channel for thread-safe processing
func pushRequestInfo(start *time.Time) {
	now := time.Now()
	requestLogChan <- RequestLog{
		StartTime:    *start,
		EndTime:      now,
		ElapsedMs:    now.Sub(*start).Milliseconds(),
		StartTimeStr: start.Format(time.RFC3339Nano),
		EndTimeStr:   now.Format(time.RFC3339Nano),
		StartEpochMs: start.UnixMilli(),
		EndEpochMs:   now.UnixMilli(),
	}
}

// startBatchRequestInfoProcessor handles the batching and shipping logic
func startBatchRequestInfoProcessor() {
	if os.Getenv("FOR_REAL") != "true" || os.Getenv("REQUEST_LOG_URL") == "" {
		// Consume channel to prevent blocking even if reporting is disabled
		go func() {
			for range requestLogChan {
			}
		}()
		return
	}

	// Fetch period from env or default to 5 seconds for request batching
	periodStr := os.Getenv("REQUEST_LOG_PERIOD_MS")
	periodMs, err := strconv.ParseInt(periodStr, 10, 64)
	if err != nil || periodMs <= 0 {
		periodMs = 5000
	}

	ticker := time.NewTicker(time.Duration(periodMs) * time.Millisecond)
	var batch []RequestLog

	log.Printf("Starting request info batcher every %dms to %s", periodMs, os.Getenv("REQUEST_LOG_URL"))

	for {
		select {
		case logEntry := <-requestLogChan:
			batch = append(batch, logEntry)
			// Limit batch size to prevent memory explosion
			if len(batch) > 500 {
				flushQueue <- batch
				batch = nil
			}
		case <-ticker.C:
			if len(batch) > 0 {
				flushQueue <- batch
				batch = nil
			}
		}
	}
}

var flushQueue = make(chan []RequestLog, 100)

func startFlushWorkers(n int) {
	for i := 0; i < n; i++ {
		go func() {
			for batch := range flushQueue {
				flushBatchWithRetry(batch)
			}
		}()
	}
}

// flushBatchWithRetry handles the sending of data with idempotency keys and exponential backoff
func flushBatchWithRetry(batch []RequestLog) {
	idempotencyKey := uuid.NewString()
	url := os.Getenv("REQUEST_LOG_URL")

	payload := struct {
		Data           []RequestLog `json:"data"`
		ExecutionID    string       `json:"execution_id"`
		CorrelationID  string       `json:"correlation_id"`
		Host           string       `json:"host"`
		IdempotencyKey string       `json:"idempotency_key"`
	}{
		Data:           batch,
		ExecutionID:    executionId,
		CorrelationID:  correlationID,
		Host:           hostName,
		IdempotencyKey: idempotencyKey,
	}

	jsonData, err := json.Marshal(payload)
	if err != nil {
		log.Printf("[Batch %s] Error marshalling: %v", idempotencyKey, err)
		return
	}

	maxBackoff := 10 * time.Second
	currentBackoff := 500 * time.Millisecond

	for {
		req, err := http.NewRequest("POST", url, bytes.NewBuffer(jsonData))
		if err != nil {
			log.Printf("[Batch %s] Fatal error creating request: %v", idempotencyKey, err)
			return
		}
		resp, err := httpClient.Do(req)

		success := false
		if err == nil {
			if resp.StatusCode == http.StatusAccepted {
				success = true
				resp.Body.Close()
			} else {
				log.Printf("[Batch %s] Unexpected status %d, retrying...", idempotencyKey, resp.StatusCode)
				resp.Body.Close()
			}
		}

		if success {
			return
		}

		// Wait before retry
		time.Sleep(currentBackoff)

		// Exponential backoff capped at 10s
		currentBackoff = currentBackoff * 2
		if currentBackoff > maxBackoff {
			currentBackoff = maxBackoff
		}
	}
}

func primesHandler(w http.ResponseWriter, r *http.Request) {
	if r.URL.Query().Get("async") == "true" {
		go calculatePrimes(w, r)
		w.WriteHeader(http.StatusAccepted)
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte("{\"status\": \"Processing started asynchronously\"}"))
		return
	}

	result := calculatePrimes(w, r)

	w.WriteHeader(http.StatusOK)
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(result)
}

func calculatePrimes(w http.ResponseWriter, r *http.Request) BenchmarkResult {
	if r.URL.Query().Get("correlation_id") != "" && r.URL.Query().Get("correlation_id") != correlationID {
		correlationID = r.URL.Query().Get("correlation_id")
		log.Printf("Correlation ID: %s\n", correlationID)
	}

	requestCount.Add(1)
	currentRequests.Add(1)
	start := time.Now()
	defer func() {
		pushRequestInfo(&start)
		currentRequests.Add(-1)
	}()

	intensityStr := r.URL.Query().Get("intensity")

	if intensityStr == "" {
		http.Error(w, "Invalid intensity parameter. Not provided.", http.StatusBadRequest)
		return BenchmarkResult{}
	}

	intensity, err := strconv.Atoi(intensityStr)
	if err != nil || intensity <= 0 {
		http.Error(w, "Invalid intensity parameter. Must be a positive integer.", http.StatusBadRequest)
		return BenchmarkResult{}
	}

	byAmountStr := r.URL.Query().Get("by_amount")
	byAmount := false
	if byAmountStr != "" {
		byAmount, err = strconv.ParseBool(byAmountStr)
		if err != nil {
			http.Error(w, "Invalid by_amount parameter. Must be a boolean.", http.StatusBadRequest)
			return BenchmarkResult{}
		}
	}

	limitIsTotalStr := r.URL.Query().Get("limit_is_total")
	limitIsTotal := false
	if limitIsTotalStr != "" {
		limitIsTotal, err = strconv.ParseBool(limitIsTotalStr)
		if err != nil {
			http.Error(w, "Invalid limit_is_total parameter. Must be a boolean.", http.StatusBadRequest)
			return BenchmarkResult{}
		}
	}

	startTime := time.Now()
	primes := findPrimes(intensity, byAmount, limitIsTotal)
	duration := time.Since(startTime).Seconds()

	result := BenchmarkResult{
		Duration:     duration,
		Intensity:    intensity,
		ByAmount:     byAmount,
		LimitIsTotal: limitIsTotal,
		PrimesFound:  primes,
		Host:         hostName,
	}
	return result
}

func main() {
	startedAt = time.Now()
	executionId = uuid.NewString()
	hostName, _ = os.Hostname()

	detectEnvironment()

	startFlushWorkers(10)

	// Start the periodic stats sender
	go sendStatsPeriodically()

	// Start the race-free request info batch processor
	go startBatchRequestInfoProcessor()

	http.HandleFunc("/health", healthHandler)
	http.HandleFunc("/primes", primesHandler)
	http.HandleFunc("/stats", statsHandler)
	http.HandleFunc("/sudoku", sudokuHandler)

	port := os.Getenv("PORT")
	if port == "" {
		port = "3000"
	}

	log.Printf("Starting server on port %s...", port)
	if err := http.ListenAndServe(":"+port, nil); err != nil {
		log.Fatalf("could not start server: %v\n", err)
	}
}

func sendStatsPeriodically() {
	if os.Getenv("FOR_REAL") != "true" || os.Getenv("STATS_URL") == "" {
		log.Println("Stats reporting disabled (FOR_REAL/STATS_URL)")
		return
	}

	ms, _ := strconv.ParseInt(os.Getenv("STATS_PERIOD"), 10, 64)
	if ms <= 0 {
		ms = 250
	}

	log.Printf("Sending stats periodically every %d milliseconds to %s\n", ms, os.Getenv("STATS_URL"))

	ticker := time.NewTicker(time.Duration(ms) * time.Millisecond)
	for range ticker.C {
		go func() {
			stats := getStats()
			idempotencyKey := uuid.NewString()
			stats.IdempotencyKey = idempotencyKey

			jsonData, err := json.Marshal(stats)
			if err != nil {
				log.Printf("[Stats %s] Error marshalling stats: %v", idempotencyKey, err)
				return
			}

			url := os.Getenv("STATS_URL")
			maxBackoff := 10 * time.Second
			currentBackoff := 500 * time.Millisecond
			maxRetries := 5

			for i := 0; i < maxRetries; i++ {
				req, err := http.NewRequest("POST", url, bytes.NewBuffer(jsonData))
				if err != nil {
					log.Printf("[Stats %s] Fatal error creating request: %v", idempotencyKey, err)
					return
				}

				resp, err := httpClient.Do(req)

				success := false
				if err == nil {
					if resp.StatusCode == http.StatusAccepted {
						success = true
						resp.Body.Close()
					} else {
						log.Printf("[Stats %s] Unexpected status %d, retrying (%d/%d)...", idempotencyKey, resp.StatusCode, i+1, maxRetries)
						resp.Body.Close()
					}
				}

				if success {
					return
				}

				if i < maxRetries-1 {
					time.Sleep(currentBackoff)
					currentBackoff = currentBackoff * 2
					if currentBackoff > maxBackoff {
						currentBackoff = maxBackoff
					}
				}
			}
		}()
	}
}

func statsHandler(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(getStats())
}

var environmentLogged bool

// Helper to read file and return uint64
func readUint64(path string) uint64 {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0
	}
	val, _ := strconv.ParseUint(strings.TrimSpace(string(data)), 10, 64)
	return val
}

var (
	isCgroupV1 bool
	isCgroupV2 bool

	cgroupV1UsagePath string
	cgroupV1LimitPath string
	cgroupV2UsagePath string
	cgroupV2LimitPath string

	logEnvOnce sync.Once
)

func detectEnvironment() {
	if _, err := os.Stat("/sys/fs/cgroup/memory.current"); err == nil {
		isCgroupV2 = true
		cgroupV2UsagePath = "/sys/fs/cgroup/memory.current"
		cgroupV2LimitPath = "/sys/fs/cgroup/memory.max"
		return
	}

	if _, err := os.Stat("/sys/fs/cgroup/memory/memory.usage_in_bytes"); err == nil {
		isCgroupV1 = true
		cgroupV1UsagePath = "/sys/fs/cgroup/memory/memory.usage_in_bytes"
		cgroupV1LimitPath = "/sys/fs/cgroup/memory/memory.limit_in_bytes"
	}
}

func getContainerMemStats() (used uint64, total uint64) {
	var limitStr string

	switch {
	case isCgroupV2:
		used = readUint64(cgroupV2UsagePath)
		limitStrBytes, _ := os.ReadFile(cgroupV2LimitPath)
		limitStr = strings.TrimSpace(string(limitStrBytes))

	case isCgroupV1:
		used = readUint64(cgroupV1UsagePath)
		limitStrBytes, _ := os.ReadFile(cgroupV1LimitPath)
		limitStr = strings.TrimSpace(string(limitStrBytes))

	default:
		// Should never happen if detectEnvironment is called correctly
		return 0, 0
	}

	hostMem, _ := mem.VirtualMemory()

	// Handle "unlimited" memory
	if limitStr == "" || limitStr == "max" {
		total = hostMem.Total
	} else {
		total, _ = strconv.ParseUint(limitStr, 10, 64)
		if total > hostMem.Total {
			total = hostMem.Total
		}
	}

	logEnvOnce.Do(func() {
		version := "v1"
		if isCgroupV2 {
			version = "v2"
		}
		log.Printf("Running in container (Cgroups %s). Limit: %s", version, limitStr)
	})

	return used, total
}

type Stats struct {
	MemPercent       float64 `json:"mem_percent"`
	TotalMemBytes    uint64  `json:"total_mem_bytes"`
	TotalMemHuman    string  `json:"total_mem_human"`
	UsedMemBytes     uint64  `json:"used_mem_bytes"`
	UsedMemHuman     string  `json:"used_mem_human"`
	FreeMemBytes     uint64  `json:"free_mem_bytes"`
	FreeMemHuman     string  `json:"free_mem_human"`
	CpuPercent       float64 `json:"cpu_percent"`
	Timestamp        string  `json:"timestamp"`
	Epoch            int64   `json:"epoch"`
	CorrelationID    string  `json:"correlation_id"`
	Host             string  `json:"host"`
	ExecutionID      string  `json:"execution_id"`
	StatsOrigin      string  `json:"stats_origin"`
	ReceivedRequests uint64  `json:"received_requests"`
	CurrentRequests  int64   `json:"current_requests"`
	IdempotencyKey   string  `json:"idempotency_key"`
	StartedAt        string  `json:"started_at"`
}

func getStats() Stats {
	var usedMem, totalMem uint64
	var usedPercent float64

	// Logic to decide between Host or Container stats
	isV2 := false
	if _, err := os.Stat("/sys/fs/cgroup/memory.current"); err == nil {
		isV2 = true
	}
	isV1 := false
	if _, err := os.Stat("/sys/fs/cgroup/memory/memory.usage_in_bytes"); err == nil {
		isV1 = true
	}

	if isV1 || isV2 {
		usedMem, totalMem = getContainerMemStats()
		if totalMem > 0 {
			usedPercent = (float64(usedMem) / float64(totalMem)) * 100
		}
	} else {
		if !environmentLogged {
			environmentLogged = true
			log.Println("Running in host mode")
		}
		m, _ := mem.VirtualMemory()
		usedMem = m.Used
		totalMem = m.Total
		usedPercent = m.UsedPercent
	}

	cpuPercent, _ := cpu.Percent(0, false)

	now := time.Now()
	stats := Stats{
		MemPercent:       usedPercent,
		TotalMemBytes:    totalMem,
		TotalMemHuman:    humanBytes(totalMem),
		UsedMemBytes:     usedMem,
		UsedMemHuman:     humanBytes(usedMem),
		FreeMemBytes:     totalMem - usedMem,
		FreeMemHuman:     humanBytes(totalMem - usedMem),
		CpuPercent:       cpuPercent[0],
		Timestamp:        now.Format("2006-01-02T15:04:05.999Z"),
		Epoch:            now.UnixMilli(),
		CorrelationID:    correlationID,
		Host:             hostName,
		ExecutionID:      executionId,
		StatsOrigin:      os.Getenv("STATS_ORIGIN"),
		ReceivedRequests: requestCount.Load(),
		CurrentRequests:  currentRequests.Load(),
		StartedAt:        startedAt.Format(time.RFC3339Nano),
	}
	//todo verificar oq tem de diferente no envio dos stats
	return stats
}

func humanBytes(b uint64) string {
	const unit = 1024
	if b < unit {
		return fmt.Sprintf("%d B", b)
	}
	div, exp := unit, 0
	for n := b / unit; n >= unit; n /= unit {
		div *= unit
		exp++
	}
	return fmt.Sprintf("%.1f %cB", float64(b)/float64(div), "KMGTPE"[exp])
}

// FOR_REAL=true STATS_URL=https://tcc-collector.servidor.marcos-travasso.dev.br/stats STATS_ORIGIN=dev go run .
