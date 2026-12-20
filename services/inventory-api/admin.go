package main

import (
	"context"
	"expvar"
	"log"
	"net/http"
	"runtime"
	"time"

	"github.com/jackc/pgx/v5"
)

// Operations endpoints for the warehouse team.

func varsHandler() http.Handler { return expvar.Handler() }

func (s *server) settings() map[string]string {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	out := map[string]string{}
	rows, err := s.db.Query(ctx, `SELECT key, value FROM inventory_settings ORDER BY key`)
	if err != nil {
		log.Printf("settings: %v", err)
		out["error"] = "settings unavailable"
		return out
	}
	type kv struct{ k, v string }
	pairs, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (kv, error) {
		var p kv
		err := row.Scan(&p.k, &p.v)
		return p, err
	})
	if err != nil {
		log.Printf("settings: %v", err)
		out["error"] = "settings unavailable"
		return out
	}
	for _, p := range pairs {
		out[p.k] = p.v
	}
	return out
}

func (s *server) publishVars() {
	expvar.NewString("version").Set(version)
	expvar.Publish("uptime_seconds", expvar.Func(func() any { return int64(time.Since(s.started).Seconds()) }))
	expvar.Publish("goroutines", expvar.Func(func() any { return runtime.NumGoroutine() }))
	expvar.Publish("settings", expvar.Func(func() any { return s.settings() }))
	expvar.Publish("exports_loaded", expvar.Func(func() any { return s.exports.names() }))
	expvar.Publish("db_pool", expvar.Func(func() any {
		st := s.db.Stat()
		return map[string]int32{"total": st.TotalConns(), "idle": st.IdleConns(), "max": st.MaxConns()}
	}))
}

func (s *server) adminIndex(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"service": "inventory admin",
		"endpoints": []string{
			"GET /admin/debug/vars",
			"GET /admin/exports",
			"GET /admin/reservations",
		},
	})
}

func (s *server) adminExports(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"scheduled": s.scheduled()})
}

func (s *server) adminReservations(w http.ResponseWriter, r *http.Request) {
	list, err := s.recentReservations(r.Context())
	if err != nil {
		log.Printf("reservations: %v", err)
		writeError(w, http.StatusInternalServerError, "could not read reservations")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"reservations": list})
}
