package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

type orderLine struct {
	ProductID int32 `json:"product_id"`
	Qty       int32 `json:"qty"`
	UnitPrice int32 `json:"unit_price"`
	LineTotal int32 `json:"line_total"`
}

// readObject decodes one JSON object into its members as they arrive on the
// stream.
func readObject(dec *json.Decoder) (map[string]json.RawMessage, error) {
	tok, err := dec.Token()
	if err != nil {
		return nil, err
	}
	if d, ok := tok.(json.Delim); !ok || d != '{' {
		return nil, fmt.Errorf("expected an object")
	}
	out := map[string]json.RawMessage{}
	for dec.More() {
		tok, err := dec.Token()
		if err != nil {
			return nil, err
		}
		name, _ := tok.(string)
		var value json.RawMessage
		if err := dec.Decode(&value); err != nil {
			return nil, err
		}
		if _, seen := out[name]; !seen {
			out[name] = value
		}
	}
	_, err = dec.Token()
	return out, err
}

func parseLines(body io.Reader) ([]orderLine, error) {
	dec := json.NewDecoder(body)
	order, err := readObject(dec)
	if err != nil {
		return nil, err
	}
	raw, ok := order["lines"]
	if !ok {
		return nil, fmt.Errorf("no lines")
	}
	ld := json.NewDecoder(strings.NewReader(string(raw)))
	if _, err := ld.Token(); err != nil {
		return nil, err
	}
	var lines []orderLine
	for ld.More() {
		fields, err := readObject(ld)
		if err != nil {
			return nil, err
		}
		var l orderLine
		for name, dst := range map[string]*int32{"product_id": &l.ProductID, "qty": &l.Qty, "unit_price": &l.UnitPrice} {
			if v, ok := fields[name]; ok {
				if err := json.Unmarshal(v, dst); err != nil {
					return nil, fmt.Errorf("%s: %v", name, err)
				}
			}
		}
		lines = append(lines, l)
	}
	return lines, nil
}

type reservation struct {
	Reference  string      `json:"reservation"`
	Lines      []orderLine `json:"lines"`
	TotalCents int32       `json:"total_cents"`
}

func newReference() string {
	id := make([]byte, 4)
	rand.Read(id)
	return "R-" + strings.ToUpper(hex.EncodeToString(id))
}

func (s *server) reserve(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", http.MethodPost)
		writeError(w, http.StatusMethodNotAllowed, "use POST")
		return
	}
	lines, err := parseLines(io.LimitReader(r.Body, 1<<20))
	if err != nil || len(lines) == 0 || len(lines) > 50 {
		writeError(w, http.StatusBadRequest, "invalid order")
		return
	}
	res := reservation{Reference: newReference(), Lines: lines}
	for i := range res.Lines {
		l := &res.Lines[i]
		if l.ProductID <= 0 || l.Qty <= 0 || l.UnitPrice <= 0 {
			writeError(w, http.StatusBadRequest, "invalid order line")
			return
		}
		l.LineTotal = l.Qty * l.UnitPrice
		res.TotalCents += l.LineTotal
	}
	var customer *int32
	if v, err := strconv.ParseInt(r.Header.Get("X-Customer-Id"), 10, 32); err == nil {
		c := int32(v)
		customer = &c
	}
	err = s.record(r.Context(), res, customer)
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23503" {
		writeError(w, http.StatusConflict, "unknown product")
		return
	}
	if err != nil {
		log.Printf("reserve: %v", err)
		writeError(w, http.StatusInternalServerError, "could not reserve stock")
		return
	}
	writeJSON(w, http.StatusCreated, res)
}

func (s *server) record(ctx context.Context, res reservation, customer *int32) error {
	return pgx.BeginFunc(ctx, s.db, func(tx pgx.Tx) error {
		var id int32
		err := tx.QueryRow(ctx,
			`INSERT INTO stock_reservations (reference, customer_id, line_count, total_cents, created_at)
			 VALUES ($1, $2, $3, $4, now()) RETURNING id`,
			res.Reference, customer, len(res.Lines), res.TotalCents).Scan(&id)
		if err != nil {
			return err
		}
		for _, l := range res.Lines {
			_, err := tx.Exec(ctx,
				`INSERT INTO stock_reservation_lines (reservation_id, product_id, qty, unit_price_cents, line_total_cents)
				 VALUES ($1, $2, $3, $4, $5)`,
				id, l.ProductID, l.Qty, l.UnitPrice, l.LineTotal)
			if err != nil {
				return err
			}
		}
		return nil
	})
}

type reservationSummary struct {
	Reference  string `json:"reservation"`
	CustomerID *int32 `json:"customer_id"`
	Lines      int32  `json:"lines"`
	TotalCents int32  `json:"total_cents"`
	CreatedAt  string `json:"created_at"`
}

func (s *server) recentReservations(ctx context.Context) ([]reservationSummary, error) {
	rows, err := s.db.Query(ctx,
		`SELECT reference, customer_id, line_count, total_cents, to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS')
		   FROM stock_reservations ORDER BY id DESC LIMIT 25`)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (reservationSummary, error) {
		var r reservationSummary
		err := row.Scan(&r.Reference, &r.CustomerID, &r.Lines, &r.TotalCents, &r.CreatedAt)
		return r, err
	})
}
