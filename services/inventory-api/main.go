// Northgate inventory service: stock levels, order reservations, product images and the
// scheduled data exports the back office downloads.
package main

import (
	"context"
	"errors"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

type config struct {
	httpAddr   string
	grpcAddr   string
	dataDir    string
	dbURL      string
	catalogURL string
	runAs      int
}

func env(name, fallback string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return fallback
}

func loadConfig() config {
	runAs, err := strconv.Atoi(env("RUN_AS_UID", "65532"))
	if err != nil {
		log.Fatalf("RUN_AS_UID: %v", err)
	}
	return config{
		httpAddr:   env("HTTP_ADDR", ":8080"),
		grpcAddr:   env("GRPC_ADDR", ":9090"),
		dataDir:    env("DATA_DIR", "/data"),
		dbURL:      os.Getenv("DATABASE_URL"),
		catalogURL: os.Getenv("CATALOG_DATABASE_URL"),
		runAs:      runAs,
	}
}

func healthCheck(addr string) {
	if strings.HasPrefix(addr, ":") {
		addr = "127.0.0.1" + addr
	}
	c, err := net.DialTimeout("tcp", addr, 2*time.Second)
	if err != nil {
		os.Exit(1)
	}
	c.Close()
}

func main() {
	cfg := loadConfig()
	if len(os.Args) > 1 && os.Args[1] == "-check" {
		healthCheck(cfg.httpAddr)
		return
	}
	if cfg.dbURL == "" || cfg.catalogURL == "" {
		log.Fatal("DATABASE_URL and CATALOG_DATABASE_URL must be set")
	}
	ctx := context.Background()
	db, err := pgxpool.New(ctx, cfg.dbURL)
	if err != nil {
		log.Fatalf("database: %v", err)
	}
	catalog, err := pgxpool.New(ctx, cfg.catalogURL)
	if err != nil {
		log.Fatalf("catalogue database: %v", err)
	}
	data, err := os.OpenRoot(cfg.dataDir)
	if err != nil {
		log.Fatalf("data volume: %v", err)
	}
	// The export archive is readable by root only, so it is loaded before privileges are dropped.
	archive, err := loadExports(filepath.Join(cfg.dataDir, "exports"))
	if err != nil {
		log.Fatalf("exports: %v", err)
	}
	if err := dropPrivileges(cfg.runAs); err != nil {
		log.Fatalf("dropping privileges: %v", err)
	}

	srv := &server{
		db:         db,
		catalog:    catalog,
		data:       data,
		sheetsDir:  filepath.Join(cfg.dataDir, "datasheets"),
		exports:    archive,
		signer:     newSigner(),
		started:    time.Now(),
		categories: map[string]int{},
	}
	srv.publishVars()

	go func() {
		if err := serveGRPC(cfg.grpcAddr, srv); err != nil {
			log.Fatalf("grpc: %v", err)
		}
	}()

	httpSrv := &http.Server{
		Addr:              cfg.httpAddr,
		Handler:           srv.routes(),
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       90 * time.Second,
	}
	log.Printf("inventory listening on %s (grpc %s), %d exports loaded", cfg.httpAddr, cfg.grpcAddr, len(archive))
	if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}
