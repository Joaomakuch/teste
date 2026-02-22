package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
)

// --- Structs for /stats ---

type StatPayload struct {
	IdempotencyKey   string  `json:"idempotency_key"`
	CorrelationID    string  `json:"correlation_id"`
	CPUPercent       float64 `json:"cpu_percent"`
	CurrentRequests  int     `json:"current_requests"`
	Epoch            int64   `json:"epoch"`
	ExecutionID      string  `json:"execution_id"`
	FreeMemBytes     int64   `json:"free_mem_bytes"`
	FreeMemHuman     string  `json:"free_mem_human"`
	Host             string  `json:"host"`
	MemPercent       float64 `json:"mem_percent"`
	ReceivedRequests int     `json:"received_requests"`
	StatsOrigin      string  `json:"stats_origin"`
	TimestampStr     string  `json:"timestamp"`
	TotalMemBytes    int64   `json:"total_mem_bytes"`
	TotalMemHuman    string  `json:"total_mem_human"`
	UsedMemBytes     int64   `json:"used_mem_bytes"`
	UsedMemHuman     string  `json:"used_mem_human"`
}

// --- Structs for /requests ---

type RequestItem struct {
	StartTime    string `json:"start_time"`
	EndTime      string `json:"end_time"`
	ElapsedMs    int64  `json:"elapsed_ms"`
	StartEpochMs int64  `json:"start_epoch_ms"`
	EndEpochMs   int64  `json:"end_epoch_ms"`
}

type BulkRequestPayload struct {
	IdempotencyKey string        `json:"idempotency_key"`
	CorrelationID  string        `json:"correlation_id"`
	ExecutionID    string        `json:"execution_id"`
	Host           string        `json:"host"`
	Data           []RequestItem `json:"data"`
}

var (
	db           *sql.DB
	statsQueue   chan StatPayload
	requestQueue chan BulkRequestPayload
)

func main() {
	if err := initDB(); err != nil {
		log.Fatalf("Failed to initialize database: %v", err)
	}
	defer db.Close()

	statsQueue = make(chan StatPayload, 10000)
	requestQueue = make(chan BulkRequestPayload, 5000)

	go statsWorker()
	go requestsWorker()

	http.HandleFunc("/stats", handleStatsInsert)
	http.HandleFunc("/requests", handleRequestsInsert)

	port := "4000"
	log.Printf("Server listening on :%s", port)
	if err := http.ListenAndServe(":"+port, nil); err != nil {
		log.Fatalf("Server failed: %v", err)
	}
}

func initDB() error {
	connStr := os.Getenv("DATABASE_URL")
	if connStr == "" {
		return fmt.Errorf("DATABASE_URL not set")
	}

	var err error
	db, err = sql.Open("pgx", connStr)
	if err != nil {
		return err
	}

	db.SetMaxOpenConns(25)
	db.SetMaxIdleConns(25)
	db.SetConnMaxLifetime(5 * time.Minute)

	return db.Ping()
}

func handleStatsInsert(w http.ResponseWriter, r *http.Request) {
	var p StatPayload
	if err := json.NewDecoder(r.Body).Decode(&p); err != nil {
		http.Error(w, "Invalid JSON", http.StatusBadRequest)
		return
	}
	if p.IdempotencyKey == "" {
		http.Error(w, "idempotency_key is required", http.StatusBadRequest)
		return
	}
	statsQueue <- p
	w.WriteHeader(http.StatusAccepted)
}

func handleRequestsInsert(w http.ResponseWriter, r *http.Request) {
	var p BulkRequestPayload
	if err := json.NewDecoder(r.Body).Decode(&p); err != nil {
		http.Error(w, "Invalid JSON", http.StatusBadRequest)
		return
	}
	if p.IdempotencyKey == "" {
		http.Error(w, "idempotency_key is required", http.StatusBadRequest)
		return
	}
	requestQueue <- p
	w.WriteHeader(http.StatusAccepted)
}

func statsWorker() {
	// Use ON CONFLICT DO NOTHING to handle idempotency at the DB level
	query := `INSERT INTO tcc_stats (
          correlation_id, cpu_percent, current_requests, epoch, execution_id,
          free_mem_bytes, free_mem_human, host, mem_percent, received_requests,
          stats_origin, timestamp, total_mem_bytes, total_mem_human,
          used_mem_bytes, used_mem_human, idempotency_key
       ) VALUES (
          $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17
       ) ON CONFLICT (idempotency_key) DO NOTHING`

	for payload := range statsQueue {
		parsedTime, _ := time.Parse(time.RFC3339, payload.TimestampStr)
		_, err := db.Exec(query,
			payload.CorrelationID,
			payload.CPUPercent,
			payload.CurrentRequests,
			payload.Epoch,
			payload.ExecutionID,
			payload.FreeMemBytes,
			payload.FreeMemHuman,
			payload.Host,
			payload.MemPercent,
			payload.ReceivedRequests,
			payload.StatsOrigin,
			parsedTime,
			payload.TotalMemBytes,
			payload.TotalMemHuman,
			payload.UsedMemBytes,
			payload.UsedMemHuman,
			payload.IdempotencyKey,
		)
		if err != nil {
			log.Printf("DB Error (stats): %v", err)
		}
	}
}

func requestsWorker() {
	// For bulk requests, we append an index to the idempotency key for each sub-item
	// to ensure that if a request is retried, the whole batch is protected.
	query := `INSERT INTO tcc_requests (
				correlation_id, execution_id, host, start_time, end_time, 
				elapsed_ms, start_epoch_ms, end_epoch_ms, idempotency_key
			  ) 
              VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
			  ON CONFLICT (idempotency_key) DO NOTHING`

	for p := range requestQueue {
		tx, err := db.Begin()
		if err != nil {
			log.Printf("Tx Begin Error: %v", err)
			continue
		}

		stmt, _ := tx.Prepare(query)

		for i, item := range p.Data {
			startT, _ := time.Parse(time.RFC3339, item.StartTime)
			endT, _ := time.Parse(time.RFC3339, item.EndTime)

			// We create a unique key for each item in the batch derived from the request key
			itemKey := fmt.Sprintf("%s_%d", p.IdempotencyKey, i)

			_, err := stmt.Exec(
				p.CorrelationID, p.ExecutionID, p.Host,
				startT, endT, item.ElapsedMs, item.StartEpochMs, item.EndEpochMs,
				itemKey,
			)
			if err != nil {
				log.Printf("Insert error in batch: %v", err)
			}
		}

		stmt.Close()
		tx.Commit()
	}
}
