package main

import (
	"archive/tar"
	"bufio" // Used for reading user input and line-by-line file processing
	"bytes" // Used for capturing output buffer and JSON payload
	"compress/gzip"
	"encoding/json" // Added for creating the Discord webhook payload and unmarshaling K6 logs
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/google/uuid"
)

// --- Configuration ---
const (
	repoRootRel                     = ".."
	baremetalDir                    = "../environments/baremetal"
	cloudDir                        = "../environments/cloud"
	k6Dir                           = "../k6"
	analysisDir                     = "../analysis"
	maxHealthCheckAttempts          = 75
	healthCheckInterval             = 5 * time.Second
	maxCurrentRequestsCheckAttempts = 50
	currentRequestsCheckInterval    = 5 * time.Second
	discordWebhookURL               = "https://discordapp.com/api/webhooks/1439234514235691221/QXpBzdoAanq_oCu7J-N19BJTu6Ez3nGQXzZb_ljnRvuifsF9J-oInSx9xiY1AXQ3rNZQ"
)

var allSeenHosts []string
var desiredHostsCount int

// --- K6 Log Structs for Parsing (for memory-efficient CSV conversion) ---

// K6Data represents the 'data' field inside a K6 metric log line.
// We only need the time and value fields for the CSV output.
type K6Data struct {
	Time  string  `json:"time"`
	Value float64 `json:"value"`
}

// K6Log represents the essential structure of a K6 log line for unmarshaling.
type K6Log struct {
	Metric string `json:"metric"`
	Type   string `json:"type"`
	Data   K6Data `json:"data"`
}

// --- Helper Functions ---

// formatDuration converts a time.Duration into a human-readable string (e.g., "1 h 2 m 3 s" or "30 s").
func formatDuration(d time.Duration) string {
	// Round to the nearest second for cleaner output in reports
	d = d.Round(time.Second)

	if d < time.Minute {
		// For durations less than a minute, show in seconds with two decimals for precision
		return fmt.Sprintf("%.2f s", d.Seconds())
	}

	// Calculate hours, minutes, and remaining seconds
	h := d / time.Hour
	m := (d % time.Hour) / time.Minute
	s := (d % time.Minute) / time.Second

	var parts []string
	if h > 0 {
		parts = append(parts, fmt.Sprintf("%d h", h))
	}
	if m > 0 {
		parts = append(parts, fmt.Sprintf("%d m", m))
	}
	// Always show seconds if there is no hours/minutes, or if seconds is non-zero
	if s > 0 || len(parts) == 0 {
		parts = append(parts, fmt.Sprintf("%d s", s))
	}

	// If duration is 0, return 0 s
	if len(parts) == 0 {
		return "0 s"
	}
	return strings.Join(parts, " ")
}

type stdoutWrapper struct {
}

func (s *stdoutWrapper) Write(data []byte) (int, error) {
	if strings.Contains(string(data), "level=warning msg=\"Request Failed\"") {
		return len(data), nil
	}

	return os.Stdout.Write(data)
}

func findBinary(name string) (string, error) {
	// tenta resolver via PATH primeiro
	if p, err := exec.LookPath(name); err == nil {
		return p, nil
	}

	// fallback: whereis
	out, err := exec.Command("whereis", "-b", name).Output()
	if err != nil {
		return "", fmt.Errorf("failed to run whereis for %s: %w", name, err)
	}

	parts := strings.Fields(string(out))
	// formato típico: "k6: /usr/bin/k6"
	for _, p := range parts {
		if strings.HasPrefix(p, "/") {
			return p, nil
		}
	}

	return "", fmt.Errorf("binary %s not found via PATH or whereis", name)
}

// runCommand executes a command in the specified directory, streams its output
// to stdout/stderr in real-time, and captures the combined output for return.
func runCommand(dir, name string, args ...string) (string, error) {
	log.Printf("\n--- Running Command: %s %s (in %s) ---\n", name, strings.Join(args, " "), dir)

	// Expand the user's home directory (~)
	expandedDir := expandTilde(dir)

	cmd := exec.Command(name, args...)
	cmd.Dir = expandedDir

	// Buffer to capture the output for the return value (e.g., for URL extraction)
	var outputBuffer bytes.Buffer

	// Create a MultiWriter to stream the output to both the standard output (for the user)
	// and the buffer (for the function's return value).
	mw := io.MultiWriter(&stdoutWrapper{}, &outputBuffer)
	cmd.Stdout = mw
	cmd.Stderr = mw

	// Execute the command and wait for completion. Output streams directly.
	err := cmd.Run()
	outputStr := outputBuffer.String() // Capture the combined output from the buffer

	if err != nil {
		log.Printf("!!! Command Failed: %s\n", err)
	}
	// IMPORTANT: We no longer print the output buffer here, as it was streamed above.
	return outputStr, err
}

// expandTilde replaces a leading "~/" with the current user's home directory.
func expandTilde(path string) string {
	if strings.HasPrefix(path, "~/") {
		home, err := os.UserHomeDir()
		if err == nil {
			path = strings.Replace(path, "~", home, 1)
		}
	}
	return path
}

// waitForHealthCheck polls the given URL until it returns a 200 status.
func waitForHealthCheck(url string) error {
	fullURL := url + "/stats"
	log.Printf("\n--- Starting Health Check: %s ---\n", fullURL)

	var newHosts []string
	minimumChecks := 3 * desiredHostsCount
	doneChecks := 0

	for i := 0; i < maxHealthCheckAttempts; i++ {
		client := http.Client{Timeout: 15 * time.Second}
		resp, err := client.Get(fullURL)

		if err == nil && resp.StatusCode == http.StatusOK {
			var result struct {
				Host string `json:"host"`
			}
			if err = json.NewDecoder(resp.Body).Decode(&result); err == nil {
				resp.Body.Close()
				if !slices.Contains(allSeenHosts, result.Host) && !slices.Contains(newHosts, result.Host) {
					newHosts = append(newHosts, result.Host)
				} else if slices.Contains(allSeenHosts, result.Host) {
					log.Printf("Host %s has already been seen in previous checks. Deducting tries.\n", result.Host)
					i -= 10
					if i < 0 {
						i = 0
					}
					time.Sleep(healthCheckInterval)
					doneChecks = 0
					continue
				}

				if len(newHosts) == desiredHostsCount {
					if doneChecks < minimumChecks {
						doneChecks++
					}

					if doneChecks >= minimumChecks {
						log.Printf("Health check passed! Status %d, new hosts detected: %v.\n", resp.StatusCode, newHosts)
						allSeenHosts = append(allSeenHosts, newHosts...)
						return nil
					}
					log.Printf("All desired hosts detected (%d/%d). Performing additional checks (%d/%d)...\n",
						len(newHosts), desiredHostsCount, doneChecks, minimumChecks)
					time.Sleep(50 * time.Millisecond)
					continue
				}

				time.Sleep(healthCheckInterval)
			}
		}

		status := "Unknown"
		if resp != nil {
			status = fmt.Sprintf("%d", resp.StatusCode)
		}

		log.Printf("Attempt %d/%d: Health check failed (Status: %s, Error: %v, New/Expected: %d/%d). Retrying in %v...\n",
			i+1, maxHealthCheckAttempts, status, err, len(newHosts), desiredHostsCount, healthCheckInterval)

		time.Sleep(healthCheckInterval)
	}

	return fmt.Errorf("health check failed after %d attempts", maxHealthCheckAttempts)
}

func waitForCurrentRequestsCheck(url string) {
	fullURL := url + "/stats"
	log.Printf("\n--- Starting Current Requests Check: %s ---\n", fullURL)

	checkedHosts := make(map[string]bool)

	for i := 0; i < maxCurrentRequestsCheckAttempts; i++ {
		currentRequests := -1
		client := http.Client{Timeout: 15 * time.Second}
		resp, err := client.Get(fullURL)

		// If no network error occurred and status is 200, check the JSON for current_requests == 0.
		if err == nil && resp.StatusCode == http.StatusOK {
			var result struct {
				CurrentRequests int    `json:"current_requests"`
				Host            string `json:"host"`
			}
			if err = json.NewDecoder(resp.Body).Decode(&result); err == nil {
				resp.Body.Close()
				if result.CurrentRequests == 0 {
					checkedHosts[result.Host] = true

					if len(checkedHosts) == desiredHostsCount {
						log.Printf("All desired hosts have reported zero current requests: %v\n", checkedHosts)
						return
					}

					log.Printf("Host %s has zero current requests. Waiting for other hosts (%d/%d)...\n", result.Host, len(checkedHosts), desiredHostsCount)
					time.Sleep(currentRequestsCheckInterval)
					continue
				}
				currentRequests = result.CurrentRequests
			}
			resp.Body.Close()
		}

		status := "Unknown"
		if resp != nil {
			status = fmt.Sprintf("%d", resp.StatusCode)
		}

		log.Printf("Attempt %d/%d: Current requests check failed (Status: %s, Error: %v, Current requests: %d). Retrying in %v...\n",
			i+1, maxCurrentRequestsCheckAttempts, status, err, currentRequests, currentRequestsCheckInterval)

		time.Sleep(currentRequestsCheckInterval)
	}

	log.Printf("current requests check failed after %d attempts\n", maxCurrentRequestsCheckAttempts)
}

// extractURL attempts to find the LAST HTTP URL in the terraform output.
func extractURL(output string) (string, error) {
	// A simple regex to find a URL starting with http:// or https:// that is not followed by a quote or space.
	re := regexp.MustCompile(`(https?://[^\s",]+)`)

	// Use FindAllStringSubmatch to find all occurrences
	allMatches := re.FindAllStringSubmatch(output, -1)

	// Check if any matches were found
	if len(allMatches) > 0 {
		// Take the last match to ensure we get the latest URL from the output log.
		lastMatch := allMatches[len(allMatches)-1]

		// The URL is in the first capturing group (index 1)
		if len(lastMatch) > 1 {
			url := lastMatch[1]
			// Clean up common surrounding characters if present in the captured group
			url = strings.Trim(url, "\"'")
			return url, nil
		}
	}

	return "", fmt.Errorf("could not find an HTTP URL in terraform apply output")
}

// destroyInfrastructure runs the terraform destroy command for cleanup and returns true on success.
func destroyInfrastructure(dir string) bool {
	log.Println("\n--- Starting Cleanup (Terraform Destroy) ---")
	_, err := runCommand(dir, "terraform", "destroy", "-auto-approve")
	if err != nil {
		log.Printf("!!! Terraform Destroy FAILED for %s. Manual cleanup may be required.\n", dir)
		return false
	} else {
		log.Println("\nInfrastructure was successfully destroyed.")
		return true
	}
}

// compressDirectory creates a .tar.gz archive of the specified directory.
func compressDirectory(srcDir, destFile string) error {
	// Create output file
	outFile, err := os.Create(destFile)
	if err != nil {
		return err
	}
	defer outFile.Close()

	// Create gzip writer
	gw, err := gzip.NewWriterLevel(outFile, gzip.BestCompression)
	if err != nil {
		return err
	}
	defer gw.Close()

	// Create tar writer
	tw := tar.NewWriter(gw)
	defer tw.Close()

	// Walk through the source directory
	return filepath.Walk(srcDir, func(file string, fi os.FileInfo, err error) error {
		if err != nil {
			return err
		}

		// Create header
		header, err := tar.FileInfoHeader(fi, fi.Name())
		if err != nil {
			return err
		}

		// Ensure the name is relative to the root of the archive
		// This prevents absolute paths in the archive
		relPath, err := filepath.Rel(srcDir, file)
		if err != nil {
			return err
		}
		header.Name = relPath

		// Write header
		if err := tw.WriteHeader(header); err != nil {
			return err
		}

		// If it's a directory, we are done with this entry
		if fi.IsDir() {
			return nil
		}

		// If it's a file, copy the content
		data, err := os.Open(file)
		if err != nil {
			return err
		}
		defer data.Close()

		if _, err := io.Copy(tw, data); err != nil {
			return err
		}

		return nil
	})
}

func gzipFile(srcPath string) (string, error) {
	info, err := os.Stat(srcPath)
	if err != nil {
		return "", err
	}
	originalSize := info.Size()

	in, err := os.Open(srcPath)
	if err != nil {
		return "", err
	}
	defer in.Close()

	gzPath := srcPath + ".gz"
	out, err := os.Create(gzPath)
	if err != nil {
		return "", err
	}
	defer out.Close()

	gw, err := gzip.NewWriterLevel(out, gzip.BestCompression)
	if err != nil {
		return "", err
	}
	defer gw.Close()

	if _, err := io.Copy(gw, in); err != nil {
		return "", err
	}

	// Ensure gzip footer is written
	if err := gw.Close(); err != nil {
		return "", err
	}

	gzInfo, err := os.Stat(gzPath)
	if err != nil {
		return "", err
	}
	compressedSize := gzInfo.Size()

	ratio := float64(compressedSize) / float64(originalSize) * 100

	log.Printf(
		"Compression complete: %s → %s (%.2f%%)\n",
		humanSize(originalSize),
		humanSize(compressedSize),
		ratio,
	)

	return gzPath, nil
}

func humanSize(bytes int64) string {
	const unit = 1024
	if bytes < unit {
		return fmt.Sprintf("%d B", bytes)
	}
	div, exp := int64(unit), 0
	for n := bytes / unit; n >= unit; n /= unit {
		div *= unit
		exp++
	}
	return fmt.Sprintf("%.2f %cB", float64(bytes)/float64(div), "KMGTPE"[exp])
}

// filterK6Output opens a file, filters lines containing both "http_req_duration"
// and "Point", extracts the timestamp and value, and overwrites the original file
// with the filtered data formatted as CSV lines (time,value).
func filterK6Output(filePath string) error {
	time.Sleep(100 * time.Millisecond)
	log.Printf("--- Filtering and converting K6 output file to CSV: %s ---", filePath)

	// 1. Open the original file for reading
	inFile, err := os.Open(filePath)
	if err != nil {
		return fmt.Errorf("failed to open input file: %w", err)
	}
	// Defer closing the file until function returns
	defer inFile.Close()

	// 2. Create a temporary file for writing filtered content
	// Note: We keep the original filename but the content is now CSV.
	tempFile, err := os.CreateTemp("", "k6-filtered-*.tmp")
	if err != nil {
		return fmt.Errorf("failed to create temporary file: %w", err)
	}
	tempPath := tempFile.Name()
	// Ensure temp file is closed and cleaned up on error
	defer func() {
		tempFile.Close()
		// If the file still exists and we fail before rename, remove it
		if _, errCheck := os.Stat(tempPath); errCheck == nil {
			os.Remove(tempPath)
		}
	}()

	// 3. Scan line-by-line (memory efficient for large files)
	scanner := bufio.NewScanner(inFile)
	writer := bufio.NewWriter(tempFile)

	lineCount := 0
	filteredCount := 0

	for scanner.Scan() {
		line := scanner.Text()
		lineCount++

		// Check if the line contains BOTH target strings for the specific metric
		if strings.Contains(line, "http_req_duration") && strings.Contains(line, "Point") {
			var logEntry K6Log
			// Unmarshal the JSON line
			if unmarshalErr := json.Unmarshal([]byte(line), &logEntry); unmarshalErr != nil {
				// Log the error but continue processing lines if one line is malformed
				log.Printf("Warning: Failed to unmarshal K6 log line %d: %v", lineCount, unmarshalErr)
				continue
			}

			// Format as CSV line: "time,value"
			// Use %.6f for the value to maintain sufficient precision
			csvLine := fmt.Sprintf("%s,%.6f\n", logEntry.Data.Time, logEntry.Data.Value)

			_, writeErr := writer.WriteString(csvLine)
			if writeErr != nil {
				// Return immediately on write error
				return fmt.Errorf("failed to write to temporary file: %w", writeErr)
			}
			filteredCount++
		}
	}

	// Flush and check for scanner errors
	if err := scanner.Err(); err != nil {
		return fmt.Errorf("error reading input file: %w", err)
	}

	if err := writer.Flush(); err != nil {
		return fmt.Errorf("error flushing writer to temporary file: %w", err)
	}

	// Close file handles before rename/delete operations
	inFile.Close()
	tempFile.Close()

	gzPath, err := gzipFile(filePath)
	if err != nil {
		return fmt.Errorf("failed to gzip original file %s: %w", filePath, err)
	}

	// Remove original only AFTER successful compression
	if err := os.Remove(filePath); err != nil {
		return fmt.Errorf("failed to remove original file after compression %s: %w", filePath, err)
	}

	log.Printf("Original file compressed to: %s", gzPath)

	filePath = strings.Replace(filePath, ".json", ".csv", 1)
	if err := os.Rename(tempPath, filePath); err != nil {
		return fmt.Errorf("failed to rename temporary file to %s: %w", filePath, err)
	}

	// Remove the deferred cleanup of the temp file since the rename succeeded
	// The deferred function is redefined to be a no-op if we get here.

	log.Printf("--- Filtering and conversion successful: Kept %d lines out of %d. File replaced with CSV data. ---", filteredCount, lineCount)
	return nil
}

// sendIterativeNotification handles sending the status for a single K6 run to Discord.
func sendIterativeNotification(env, scenario string, iteration int, success bool, k6Duration time.Duration, correlationID string) {
	status := "SUCCESS"
	color := 65280 // Green
	emoji := "✅"
	if !success {
		status = "FAILURE"
		color = 16711680 // Red
		emoji = "❌"
	}

	// Use the human-readable format
	k6Exec := formatDuration(k6Duration)

	message := fmt.Sprintf("%s **K6 Run %d Status: %s**\n", emoji, iteration, status)
	message += fmt.Sprintf("\n**Correlation ID:** `%s`", correlationID)
	message += fmt.Sprintf("\n**Environment:** `%s`\n**Scenario:** `%s`", env, scenario)
	message += fmt.Sprintf("\n**k6 Execution Time:** `%s`", k6Exec)

	payload := map[string]interface{}{
		"embeds": []map[string]interface{}{
			{
				"title":       fmt.Sprintf("K6 Iteration %d Status: %s", iteration, status),
				"description": message,
				"color":       color,
				"timestamp":   time.Now().Format(time.RFC3339),
			},
		},
	}

	jsonPayload, err := json.Marshal(payload)
	if err != nil {
		log.Printf("Error marshaling JSON payload: %v", err)
		return
	}

	resp, err := http.Post(discordWebhookURL, "application/json", bytes.NewBuffer(jsonPayload))
	if err != nil {
		log.Printf("Error sending iterative Discord webhook: %v", err)
		return
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		log.Printf("Received non-success status code from Discord for iteration %d: %d", iteration, resp.StatusCode)
	} else {
		log.Printf("Successfully sent iterative Discord notification for run %d.", iteration)
	}
}

// sendNotification handles sending the final, comprehensive status to Discord.
// It includes environment preparation time and total K6 execution time.
func sendNotification(env, scenario string, overallSuccess, destroySuccess bool, correlationID string, totalDuration, tfApplyTime, totalK6Time time.Duration) {
	// Note: Using the provided discordWebhookURL constant.

	overallStatus := "SUCCESS"
	color := 65280 // Green
	emoji := "✅"
	if !overallSuccess {
		overallStatus = "FAILURE"
		color = 16711680 // Red
		emoji = "❌"
	}

	destroyStatus := "`Success`"
	if !destroySuccess {
		destroyStatus = "🚨 `Failure` 🚨"
	}

	// Calculate human-readable duration strings using the new formatDuration helper
	total := formatDuration(totalDuration)
	tfApply := formatDuration(tfApplyTime)
	k6ExecTotal := formatDuration(totalK6Time)

	message := fmt.Sprintf("%s **Automation Run %s**\n", emoji, overallStatus)
	message += fmt.Sprintf("\n**Correlation ID (Last Run):** `%s`", correlationID)
	message += fmt.Sprintf("\n**Environment:** `%s`\n**Scenario:** `%s`\n", env, scenario)
	message += fmt.Sprintf("--- **Durations** ---\n\n")
	message += fmt.Sprintf("• **Total Script Time:** `%s`\n", total)
	message += fmt.Sprintf("• **Terraform Apply (Env Prep):** `%s`\n", tfApply)
	message += fmt.Sprintf("• **Total Accumulated k6 Time:** `%s`\n\n", k6ExecTotal)
	message += fmt.Sprintf("--- **Cleanup** ---\n")
	message += fmt.Sprintf("• **Infra Destroy:** %s", destroyStatus)

	payload := map[string]interface{}{
		"embeds": []map[string]interface{}{
			{
				"title":       fmt.Sprintf("E2E Test Status: %s", overallStatus),
				"description": message,
				"color":       color,
				"timestamp":   time.Now().Format(time.RFC3339),
			},
		},
	}

	jsonPayload, err := json.Marshal(payload)
	if err != nil {
		log.Printf("Error marshaling JSON payload: %v", err)
		return
	}

	resp, err := http.Post(discordWebhookURL, "application/json", bytes.NewBuffer(jsonPayload))
	if err != nil {
		log.Printf("Error sending Discord webhook: %v", err)
		return
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		log.Printf("Received non-success status code from Discord: %d", resp.StatusCode)
	} else {
		log.Println("Successfully sent Discord notification.")
	}
}

func fileExists(path string) bool {
	info, err := os.Stat(path)
	if err != nil {
		return false
	}
	return !info.IsDir()
}

// runAnalysisScripts executes the specified Python analysis scripts for the results.
func runAnalysisScripts(outputDir string) {
	venvPython := "../analysis/venv/bin/python"

	pythonBin := venvPython
	if !fileExists(venvPython) {
		// 2) Fallback to system python (prefer python3)
		if p, err := findBinary("python3"); err == nil {
			pythonBin = p
		} else if p, err := findBinary("python"); err == nil {
			pythonBin = p
		} else {
			log.Printf("Skipping analysis scripts: venv python not found (%s) and system python not found", venvPython)
			return
		}
	}

	analysisScripts := []string{
		"../analysis/automated_analysis_database.py",
		"../analysis/automated_analysis_latency.py",
		"../analysis/automated_analysis_latency_new.py",
	}
	for _, script := range analysisScripts {
		log.Printf("Running analysis script: %s", script)
		cmd := exec.Command(pythonBin, script, "--dir", outputDir)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err := cmd.Run(); err != nil {
			log.Printf("Analysis script failed: %v", err)
		}
	}
}

func main() {
	var local bool

	terraformBin, _ := findBinary("terraform")
	awsBin, _ := findBinary("aws")
	k6Bin, _ := findBinary("k6")

	environmentPtr := flag.String("env", "baremetal", "The execution environment (baremetal or cloud).")
	rounds := flag.Int("rounds", 0, "Number of k6 rounds to execute (default 0). If equals to 0, will loop until user quits.")
	desiredHostsCountPtr := flag.Int("hosts", 1, "Number of desired hosts (default 2).")
	compress := flag.Bool("compress", true, "Compress the output directory")
	s3BucketPtr := flag.String("bucket", "tcc-results", "S3 bucket to upload the results to (optional).")
	rpsPtr := flag.Int("rps", 50, "RPS")
	intensityPtr := flag.Int("intensity", 100_000, "Intensity")

	flag.Parse()

	var tfApplyTime time.Duration
	var totalK6Time time.Duration
	var correlationID string
	var correlationIDs []string
	overallStartTime := time.Now()

	desiredHostsCount = *desiredHostsCountPtr

	environmentDir := baremetalDir
	if *environmentPtr == "cloud" {
		environmentDir = cloudDir
	} else if *environmentPtr == "local" {
		environmentDir = "."
		local = true
	}

	success := true

	log.Printf("Running workflow for environment: %s (Directory: %s)", *environmentPtr, environmentDir)

	destroyInfrastructure(environmentDir)

	cleanupDone := make(chan struct{})

	performCleanup := sync.OnceFunc(func() {
		log.Println("\n--- Initiating Cleanup and Notification ---")
		destroyOk := destroyInfrastructure(environmentDir)
		sendNotification(*environmentPtr, "cpu_bound", success, destroyOk, correlationID, time.Since(overallStartTime), tfApplyTime, totalK6Time)
		close(cleanupDone)
	})

	defer func() {
		performCleanup()
		<-cleanupDone
	}()

	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, os.Interrupt, syscall.SIGTERM, os.Interrupt)

	go func() {
		sig := <-sigChan
		log.Printf("--- Signal (%v) received. Initiating cleanup... ---", sig)
		success = false
		performCleanup()
		<-cleanupDone
		os.Exit(1)
	}()

	var applyOutput string
	var err error
	var httpURL string

	log.Println("Starting automated Terraform and k6 workflow...")

	if !local {
		tfApplyStart := time.Now()
		applyOutput, err = runCommand(environmentDir, terraformBin, "apply", "-auto-approve", "-var-file=terraform.tfvars")
		tfApplyTime = time.Since(tfApplyStart)
		if err != nil {
			log.Println("Workflow terminated: Terraform Apply failed. Cleanup will run via defer.")
			success = false
			return
		}

		httpURL, err = extractURL(applyOutput)
		if err != nil {
			log.Printf("Workflow terminated: %v. Cleanup will run via defer.\n", err)
			success = false
			return
		}
		log.Printf("!!! Detected HTTP URL: %s\n", httpURL)
	} else {
		httpURL = "http://localhost:3000"
	}

	if err = waitForHealthCheck(httpURL); err != nil {
		log.Printf("Workflow terminated: %v. Cleanup will run via defer.\n", err)
		success = false
		return
	}

	cwd, err := os.Getwd()
	if err != nil {
		log.Printf("Workflow terminated: Could not get current working directory: %v\n", err)
		success = false
		return
	}

	outputDir := fmt.Sprintf("%s/%s-%s", cwd, time.Now().Format("20060102-150405"), *environmentPtr)
	if err := os.MkdirAll(outputDir, 0755); err != nil {
		log.Printf("Workflow terminated: Could not create output directory '%s': %v\n", outputDir, err)
		success = false
		return
	}

	runCount := 0
	for runCount < *rounds {
		if runCount != 0 {
			if *environmentPtr == "cloud" {
				log.Println("\n--- Cloud Environment: Forcing New ECS Deployment for Fresh Instance ---")

				restartArgs := []string{"ecs", "update-service", "--region", "us-east-1", "--cluster", "tcc-cluster", "--service", "tcc-service", "--force-new-deployment", "--no-cli-pager"}

				_, err = runCommand(environmentDir, awsBin, restartArgs...)
				if err != nil {
					log.Printf("!!! Failed to force new ECS deployment: %v. Stopping workflow.\n", err)
					success = false
					break
				}

				log.Println("ECS Deployment initiated. Waiting for new service instance health check...")
			} else if *environmentPtr == "baremetal" {
				log.Println("\n--- Baremetal Environment: Forcing Instance Replacement via Terraform Apply ---")

				applyOutput, err = runCommand(environmentDir, terraformBin, "apply", "-auto-approve", "-var-file=terraform.tfvars", "-replace=aws_instance.docker_host")
				if err != nil {
					log.Printf("!!! Terraform Apply with -replace FAILED: %v. Stopping workflow.\n", err)
					success = false
					break
				}

				newHTTPURL, urlErr := extractURL(applyOutput)
				if urlErr != nil {
					log.Printf("!!! Failed to re-extract HTTP URL after instance replacement: %v. Stopping workflow.\n", urlErr)
					success = false
					break
				}

				if httpURL != newHTTPURL {
					log.Printf("HTTP URL changed from %s to %s after instance replacement.", httpURL, newHTTPURL)
					httpURL = newHTTPURL
				} else {
					log.Println("HTTP URL remained the same after instance replacement.")
				}

				log.Println("Instance replacement initiated. Waiting for health check on the new/reconfigured instance...")
			}

			if *environmentPtr == "cloud" || *environmentPtr == "baremetal" {
				if err = waitForHealthCheck(httpURL); err != nil {
					log.Printf("!!! Service restart successful, but health check failed after update: %v. Stopping workflow.\n", err)
					success = false
					break
				}
				log.Println("\nService instance is healthy. Ready for next K6 run.")
			}
		}

		runCount++
		log.Printf("--- Starting K6 Load Test Iteration %d ---\n", runCount)

		correlationID = uuid.NewString()
		correlationIDs = append(correlationIDs, correlationID)
		log.Printf("Generated Correlation ID for run %d: %s", runCount, correlationID)

		k6BaseDir := fmt.Sprintf("%s/raw_data", outputDir)
		err = os.Mkdir(k6BaseDir, 0755)
		k6OutputDir := fmt.Sprintf("%s/%s", k6BaseDir, correlationID)
		err = os.Mkdir(k6OutputDir, 0755)
		k6OutputFullpath := k6OutputDir + "/k6-results.json"
		k6LogFullpath := k6OutputDir + "/k6-logs.log"
		log.Printf("K6 results for run %d will be saved to: %s", runCount, k6OutputFullpath)

		k6Start := time.Now()

		k6Args := []string{
			"run", "stress_test.js",
			"-e", fmt.Sprintf("RUN_URL=%s", strings.ReplaceAll(httpURL, "http://", "")),
			"-e", fmt.Sprintf("CORRELATION_ID=%s", correlationID),
			"-e", fmt.Sprintf("RPS=%d", *rpsPtr),
			"-e", fmt.Sprintf("INTENSITY=%d", *intensityPtr),
			"--out", fmt.Sprintf("json=%s", k6OutputFullpath),
		}

		k6Success := true
		var k6Log string
		if k6Log, err = runCommand(k6Dir, k6Bin, k6Args...); err != nil {
			log.Printf("K6 test iteration %d FAILED.", runCount)
			k6Success = false
		} else {
			log.Printf("\nK6 test iteration %d completed successfully, waiting for current requests end.", runCount)
			waitForCurrentRequestsCheck(httpURL)

			err = os.WriteFile(k6LogFullpath, []byte(k6Log), 0644)
			if err != nil {
				log.Printf("Failed to write k6 log to file: %v", err)
			}
		}

		if err := filterK6Output(k6OutputFullpath); err != nil {
			log.Printf("!!! Failed to filter K6 output JSON and convert to CSV: %v. Stopping workflow.\n", err)
			k6Success = false // Mark run as failure if post-processing fails
			success = false
			break
		}

		k6DurationThisRun := time.Since(k6Start)
		totalK6Time += k6DurationThisRun

		sendIterativeNotification(*environmentPtr, "cpu_bound", runCount, k6Success, k6DurationThisRun, correlationID)

		if *rounds > 0 && runCount < *rounds {
			log.Printf("\nProceeding to next iteration (%d of %d)...", runCount+1, *rounds)
		}
	}

	if success {
		go performCleanup()

		metadata := struct {
			Environment    string   `json:"environment"`
			DesiredHosts   int      `json:"desired_hosts_count"`
			CorrelationIDs []string `json:"correlation_ids"`
			StartTime      string   `json:"start_time"`
			Scenario       string   `json:"scenario"`
			RPS            int      `json:"rps"`
			Intensity      int      `json:"intensity"`
		}{
			Environment:    *environmentPtr,
			DesiredHosts:   desiredHostsCount,
			CorrelationIDs: correlationIDs,
			StartTime:      overallStartTime.Format(time.DateTime),
			Scenario:       "cpu_bound",
			RPS:            *rpsPtr,
			Intensity:      *intensityPtr,
		}

		file, err := os.Create(outputDir + "/metadata.json")
		if err != nil {
			log.Println("Error creating file:", err)
			return
		}
		defer file.Close()

		encoder := json.NewEncoder(file)
		encoder.SetIndent("", "  ")

		if err := encoder.Encode(metadata); err != nil {
			log.Println("Error writing JSON:", err)
			return
		}

		sourceFile, err := os.Open(expandTilde(k6Dir) + "/stress_test.js")
		if err != nil {
			return
		}
		defer sourceFile.Close()

		destFile, err := os.Create(outputDir + "/stress_test.js")
		if err != nil {
			return
		}
		defer destFile.Close()

		_, err = io.Copy(destFile, sourceFile)

		log.Println("All rounds completed successfully. Running analysis scripts...")
		runAnalysisScripts(outputDir)

		if *compress {
			log.Println("Analysis completed. Compressing output directory...")
			tarGzPath := outputDir + ".tar.gz"
			if err := compressDirectory(outputDir, tarGzPath); err != nil {
				log.Printf("Failed to compress output directory: %v", err)
			} else {
				log.Printf("Output directory successfully compressed to: %s", tarGzPath)

				if *s3BucketPtr != "" {
					log.Printf("Uploading results to S3 bucket: %s...", *s3BucketPtr)
					s3URI := fmt.Sprintf("s3://%s/%s", *s3BucketPtr, filepath.Base(tarGzPath))

					if _, err := runCommand(".", "aws", "s3", "cp", tarGzPath, s3URI); err != nil {
						log.Printf("Failed to upload to S3: %v", err)
					} else {
						log.Println("Successfully uploaded results to S3.")
					}
				}
			}
		}

		<-cleanupDone
	}
}

// ./executor -env=baremetal -rounds=1 -rps=50
