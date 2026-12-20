package main

import (
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

const version = "2.3.1"

type server struct {
	db        *pgxpool.Pool // stock levels, reservations and settings
	catalog   *pgxpool.Pool // product listing
	data      *os.Root
	sheetsDir string
	exports   exportArchive
	signer    *signer
	started   time.Time

	mu         sync.Mutex
	categories map[string]int
}

func (s *server) routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /{$}", s.index)
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "ok\n") })

	mux.HandleFunc("GET /v1/products", s.listProducts)
	mux.HandleFunc("GET /v1/stock/{sku}", s.stockLevel)
	mux.HandleFunc("/v1/orders", s.reserve)
	mux.HandleFunc("GET /v1/datasheets/{name}", s.datasheet)
	mux.HandleFunc("GET /v1/exports", s.export)
	mux.HandleFunc("GET /images/{name...}", s.image)

	mux.HandleFunc("GET /admin/{$}", s.adminIndex)
	mux.Handle("GET /admin/debug/vars", varsHandler())
	mux.HandleFunc("GET /admin/exports", s.adminExports)
	mux.HandleFunc("GET /admin/reservations", s.adminReservations)

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusNotFound, map[string]string{"service": "inventory", "error": "not found"})
	})
	return logged(mux)
}

func (s *server) index(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"service": "inventory",
		"version": version,
		"endpoints": []string{
			"GET /v1/products?category=&sort=&limit=",
			"GET /v1/stock/{sku}",
			"POST /v1/orders",
			"GET /v1/datasheets/{sku}.txt",
			"GET /v1/exports?type=&period=&sig=",
			"GET /images/{name}",
		},
		"grpc": "northgate.inventory.v1.Stock on :9090",
	})
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(body); err != nil {
		log.Printf("write response: %v", err)
	}
}

func writeError(w http.ResponseWriter, status int, message string) {
	writeJSON(w, status, map[string]string{"error": message})
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(code int) {
	r.status = code
	r.ResponseWriter.WriteHeader(code)
}

func logged(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rec := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(rec, r)
		log.Printf("%s %s %d %s", r.Method, r.URL.RequestURI(), rec.status, time.Since(start).Round(time.Millisecond))
	})
}
