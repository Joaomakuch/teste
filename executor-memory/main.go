package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"regexp"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	baremetalDir       = "../environments/baremetal"
	cloudDir           = "../environments/cloud"
	healthEndpoint     = "/stats"
	killEndpoint       = "/sudoku"
	healthTimeout      = 1 * time.Second
	recoveryTimeout    = 250 * time.Millisecond
	recoveryPollDelay  = 200 * time.Millisecond
	maxRecoveryTimeout = 2 * time.Minute
)

func expandTilde(path string) string {
	if strings.HasPrefix(path, "~/") {
		home, err := os.UserHomeDir()
		if err == nil {
			path = strings.Replace(path, "~", home, 1)
		}
	}
	return path
}

type stdoutWrapper struct {
}

func (s *stdoutWrapper) Write(data []byte) (int, error) {
	if strings.Contains(string(data), "level=warning msg=\"Request Failed\"") {
		return len(data), nil
	}

	return os.Stdout.Write(data)
}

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

func extractURL(output string) (string, error) {
	re := regexp.MustCompile(`(https?://[^\s"]+)`)
	matches := re.FindAllString(output, -1)
	if len(matches) == 0 {
		return "", fmt.Errorf("no URL found in terraform output")
	}
	return matches[len(matches)-1], nil
}

func waitForHealthy(baseURL string) error {
	client := http.Client{Timeout: healthTimeout}

	for {
		resp, err := client.Get(baseURL + healthEndpoint)
		if err == nil && resp.StatusCode == http.StatusOK {
			resp.Body.Close()
			return nil
		}
		time.Sleep(1 * time.Second)
	}
}

func waitForRecovery(baseURL string) (time.Duration, time.Time, error) {
	client := http.Client{Timeout: recoveryTimeout}
	start := time.Now()

	for {
		if time.Since(start) > maxRecoveryTimeout {
			return 0, time.Time{}, fmt.Errorf("recovery timeout exceeded")
		}

		type statsResponse struct {
			StartedAt string `json:"started_at"`
		}

		resp, err := client.Get(baseURL + healthEndpoint)
		if err == nil && resp.StatusCode == http.StatusOK {
			var result statsResponse
			if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
				resp.Body.Close()
				log.Fatalf("Failed to decode response: %v", err)
			}

			resp.Body.Close()
			startedAt, _ := time.Parse(time.RFC3339Nano, result.StartedAt)
			return time.Since(start), startedAt, nil
		}

		time.Sleep(recoveryPollDelay)
	}
}

func destroyInfrastructure(dir string) {
	log.Println("Destroying infrastructure...")
	_, err := runCommand(dir, "terraform", "destroy", "-auto-approve")
	if err != nil {
		log.Printf("Terraform destroy failed: %v\n", err)
	} else {
		log.Println("Infrastructure destroyed successfully.")
	}
}

func main() {
	env := flag.String("env", "baremetal", "Environment (baremetal|cloud|local)")
	rounds := flag.Int("rounds", 1, "Number of failure rounds")
	ttk := flag.Int("ttk", 150, "Time to kill in ms for /sudoku endpoint")
	flag.Parse()

	startTime := time.Now()
	var environmentDir string
	var baseURL string
	local := false

	switch *env {
	case "cloud":
		environmentDir = cloudDir
	case "local":
		environmentDir = "."
		baseURL = "http://localhost:3000"
		local = true
	default:
		environmentDir = baremetalDir
	}

	cleanup := sync.OnceFunc(func() {
		if !local {
			destroyInfrastructure(environmentDir)
		}
	})

	defer cleanup()

	// Handle CTRL+C
	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-sigChan
		log.Println("Interrupt received, cleaning up...")
		cleanup()
		os.Exit(1)
	}()

	if !local {
		log.Println("Applying Terraform...")
		output, err := runCommand(environmentDir, "terraform", "apply", "-auto-approve", "-var-file=terraform.tfvars")
		if err != nil {
			log.Fatalf("Terraform apply failed: %v", err)
		}

		baseURL, err = extractURL(output)
		if err != nil {
			log.Fatalf("Failed to extract service URL: %v", err)
		}
	}

	log.Printf("Service URL: %s\n", baseURL)

	log.Println("Waiting for initial health...")
	if err := waitForHealthy(baseURL); err != nil {
		log.Fatalf("Initial health check failed: %v", err)
	}

	type RoundResult struct {
		Round          int           `json:"round"`
		RecoveryTime   time.Duration `json:"recovery_time"`
		RecoveryMS     int64         `json:"recovery_ms"`
		Success        bool          `json:"success"`
		ErrorMessage   string        `json:"error,omitempty"`
		ReceivedAt     string        `json:"received_at"`
		KillAt         string        `json:"kill_at"`
		StartedAt      string        `json:"started_at"`
		AfterStartedAt time.Time     `json:"app_started_at"`
		AppRecoveryMS  int64         `json:"app_recovery_ms"`
	}

	var results []RoundResult

	for i := 1; i <= *rounds; i++ {
		time.Sleep(15 * time.Second)

		log.Printf("=== Round %d ===\n", i)

		log.Println("Calling /sudoku to kill service...")
		type SudokuResponse struct {
			ReceivedAt string `json:"received_at"`
			KillAt     string `json:"kill_at"`
			StartedAt  string `json:"started_at"`
		}

		resp, err := http.Get(baseURL + killEndpoint + fmt.Sprintf("?ttk=%d", *ttk))
		if err != nil {
			log.Fatalf("Request failed: %v", err)
		}

		var result SudokuResponse
		if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
			resp.Body.Close()
			log.Fatalf("Failed to decode response: %v", err)
		}
		resp.Body.Close()
		log.Printf("Sudoku response: %+v", result)

		killAt, _ := time.Parse(time.RFC3339Nano, result.KillAt)

		time.Sleep(time.Duration(*ttk) * time.Millisecond)

		// Measure recovery
		recoveryTime, appStartedAt, err := waitForRecovery(baseURL)
		if err != nil {
			log.Printf("Recovery failed: %v\n", err)
			results = append(results, RoundResult{
				Round:        i,
				Success:      false,
				ErrorMessage: err.Error(),
			})
			continue
		}

		log.Printf("Recovered in %v\n", recoveryTime)

		results = append(results, RoundResult{
			Round:          i,
			RecoveryTime:   recoveryTime,
			RecoveryMS:     recoveryTime.Milliseconds(),
			Success:        true,
			ReceivedAt:     result.ReceivedAt,
			KillAt:         result.KillAt,
			StartedAt:      result.StartedAt,
			AfterStartedAt: appStartedAt,
			AppRecoveryMS:  appStartedAt.Sub(killAt).Milliseconds(),
		})
	}

	// Compute mean
	var total, totalApp int64
	var successCount int64
	for _, r := range results {
		if r.Success {
			total += r.RecoveryMS
			totalApp += r.AppRecoveryMS
			successCount++
		}
	}

	var mean, meanApp int64
	if successCount > 0 {
		mean = total / successCount
		meanApp = totalApp / successCount
	}

	output := map[string]interface{}{
		"environment": *env,
		"rounds":      *rounds,
		"start_time":  startTime.Format(time.RFC3339),
		"mean_ms":     mean,
		"mean_app_ms": meanApp,
		"results":     results,
	}

	fileName := fmt.Sprintf("mtr-%s-%s.json", *env, time.Now().Format("20060102-150405"))
	file, err := os.Create(fileName)
	if err != nil {
		log.Fatalf("Failed to create output file: %v", err)
	}
	defer file.Close()

	encoder := json.NewEncoder(file)
	encoder.SetIndent("", "  ")
	encoder.Encode(output)

	log.Printf("Results written to %s\n", fileName)
	log.Printf("Mean recovery time: %d ms\n", mean)
	log.Printf("Mean app recovery time: %d ms\n", meanApp)
}
