package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

type product struct {
	ID            int32  `json:"id"`
	SKU           string `json:"sku"`
	Name          string `json:"name"`
	Category      string `json:"category"`
	PriceCents    int32  `json:"price_cents"`
	Stock         int32  `json:"stock"`
	Supplier      string `json:"supplier"`
	UnitCostCents *int32 `json:"unit_cost_cents"`
	Image         string `json:"image"`
	Datasheet     string `json:"datasheet"`
}

var sortable = map[string]bool{
	"id": true, "sku": true, "name": true, "category": true, "price_cents": true,
	"stock": true, "supplier": true, "unit_cost_cents": true,
}

// orderClause turns ?sort= into an ORDER BY list: a column name, optionally followed by
// ASC or DESC. Anything else falls back to the SKU order.
func orderClause(sort string) string {
	fields := strings.Fields(sort)
	if len(fields) == 0 || !sortable[strings.ToLower(fields[0])] {
		return "sku"
	}
	return sort
}

func (s *server) listProducts(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	limit := 50
	if v := q.Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > 200 {
			writeError(w, http.StatusBadRequest, "limit must be between 1 and 200")
			return
		}
		limit = n
	}
	query := `SELECT id, sku, name, category, price_cents, stock, supplier, unit_cost_cents FROM (
	            SELECT p.id, p.sku, p.name, p.category, p.price_cents, p.stock, p.supplier, c.unit_cost_cents
	              FROM products p LEFT JOIN supplier_contracts c ON c.supplier = p.supplier
	          ) AS listing
	          WHERE $1 = '' OR category = $1
	          ORDER BY ` + orderClause(q.Get("sort")) + `
	          LIMIT $2`
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	rows, err := s.catalog.Query(ctx, query, q.Get("category"), limit)
	if err != nil {
		log.Printf("list products: %v", err)
		writeError(w, http.StatusInternalServerError, "could not list products")
		return
	}
	items, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (product, error) {
		var p product
		err := row.Scan(&p.ID, &p.SKU, &p.Name, &p.Category, &p.PriceCents, &p.Stock, &p.Supplier, &p.UnitCostCents)
		return p, err
	})
	if err != nil {
		log.Printf("list products: %v", err)
		writeError(w, http.StatusInternalServerError, "could not list products")
		return
	}
	for i := range items {
		items[i].Image = s.imageFor(r.Context(), items[i].Category)
		items[i].Datasheet = "/v1/datasheets/" + items[i].SKU + ".txt"
	}
	writeJSON(w, http.StatusOK, map[string]any{"products": items, "count": len(items)})
}

// categoryIndex numbers the categories in catalogue order; it is loaded once.
func (s *server) categoryIndex(ctx context.Context) map[string]int {
	s.mu.Lock()
	loaded := s.categories
	s.mu.Unlock()
	if len(loaded) > 0 {
		return loaded
	}
	rows, err := s.db.Query(ctx, `SELECT category FROM products GROUP BY category ORDER BY min(id)`)
	if err != nil {
		log.Printf("categories: %v", err)
		return nil
	}
	names, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if err != nil {
		log.Printf("categories: %v", err)
		return nil
	}
	index := make(map[string]int, len(names))
	for i, name := range names {
		index[name] = i + 1
	}
	s.mu.Lock()
	s.categories = index
	s.mu.Unlock()
	return index
}

// imageFor names the category picture under /images.
func (s *server) imageFor(ctx context.Context, category string) string {
	if n, ok := s.categoryIndex(ctx)[category]; ok {
		return fmt.Sprintf("/images/category-%02d.png", n)
	}
	return ""
}

type stockLevel struct {
	SKU              string `json:"sku"`
	Name             string `json:"name"`
	Stock            int32  `json:"stock"`
	ReorderThreshold int32  `json:"reorder_threshold"`
	Status           string `json:"status"`
}

func (s *server) reorderThreshold(ctx context.Context) int32 {
	const fallback = 25
	var v string
	err := s.db.QueryRow(ctx, `SELECT value FROM inventory_settings WHERE key = 'reorder_threshold'`).Scan(&v)
	if err != nil {
		log.Printf("reorder threshold: %v (using %d)", err, fallback)
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		log.Printf("reorder threshold %q: %v (using %d)", v, err, fallback)
		return fallback
	}
	return int32(n)
}

func statusFor(stock, threshold int32) string {
	switch {
	case stock <= 0:
		return "out"
	case stock <= threshold:
		return "low"
	}
	return "ok"
}

func (s *server) lookupStock(ctx context.Context, sku string) (*stockLevel, error) {
	lvl := &stockLevel{}
	err := s.db.QueryRow(ctx, `SELECT sku, name, stock FROM products WHERE sku = $1`, sku).
		Scan(&lvl.SKU, &lvl.Name, &lvl.Stock)
	if err != nil {
		return nil, err
	}
	lvl.ReorderThreshold = s.reorderThreshold(ctx)
	lvl.Status = statusFor(lvl.Stock, lvl.ReorderThreshold)
	return lvl, nil
}

func (s *server) lowStock(ctx context.Context, limit int32) ([]stockLevel, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	threshold := s.reorderThreshold(ctx)
	rows, err := s.db.Query(ctx,
		`SELECT sku, name, stock FROM products WHERE stock <= $1 ORDER BY stock, sku LIMIT $2`, threshold, limit)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (stockLevel, error) {
		var l stockLevel
		err := row.Scan(&l.SKU, &l.Name, &l.Stock)
		l.ReorderThreshold = threshold
		l.Status = statusFor(l.Stock, threshold)
		return l, err
	})
}

func (s *server) stockLevel(w http.ResponseWriter, r *http.Request) {
	lvl, err := s.lookupStock(r.Context(), r.PathValue("sku"))
	if errors.Is(err, pgx.ErrNoRows) {
		writeError(w, http.StatusNotFound, "unknown sku")
		return
	}
	if err != nil {
		log.Printf("stock level: %v", err)
		writeError(w, http.StatusInternalServerError, "could not read stock")
		return
	}
	writeJSON(w, http.StatusOK, lvl)
}
