package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

// exportArchive holds the generated export files by name, read once at start.
type exportArchive map[string][]byte

func loadExports(dir string) (exportArchive, error) {
	archive := exportArchive{}
	entries, err := os.ReadDir(dir)
	if err != nil {
		if os.IsNotExist(err) {
			return archive, nil
		}
		return nil, err
	}
	for _, e := range entries {
		if !e.Type().IsRegular() {
			continue
		}
		data, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			return nil, err
		}
		archive[e.Name()] = data
	}
	return archive, nil
}

func (a exportArchive) names() []string {
	out := make([]string, 0, len(a))
	for name := range a {
		out = append(out, name)
	}
	sort.Strings(out)
	return out
}

// signer issues download links for exports. Links are valid until the service restarts.
type signer struct {
	key []byte
}

func newSigner() *signer {
	key := make([]byte, 16)
	if _, err := rand.Read(key); err != nil {
		panic(err)
	}
	return &signer{key: key}
}

func (s *signer) sign(query string) string {
	sum := sha256.Sum256(append(append([]byte{}, s.key...), query...))
	return hex.EncodeToString(sum[:])
}

func (s *signer) link(query string) string {
	return "/v1/exports?" + query + "&sig=" + s.sign(query)
}

// verify checks the trailing sig parameter against the rest of the query string.
func (s *signer) verify(rawQuery string) bool {
	i := strings.LastIndex(rawQuery, "&sig=")
	if i < 0 {
		return false
	}
	signed, err := url.QueryUnescape(rawQuery[:i])
	if err != nil {
		return false
	}
	return hmac.Equal([]byte(s.sign(signed)), []byte(strings.ToLower(rawQuery[i+len("&sig="):])))
}

func periodLabel(period string) string {
	return strings.Map(func(r rune) rune {
		if (r >= '0' && r <= '9') || r == '-' {
			return r
		}
		return -1
	}, period)
}

func (s *server) export(w http.ResponseWriter, r *http.Request) {
	if !s.signer.verify(r.URL.RawQuery) {
		writeError(w, http.StatusForbidden, "this download link is not valid")
		return
	}
	q := r.URL.Query()
	name := q.Get("file")
	if name == "" {
		name = q.Get("type") + ".csv"
	}
	name = path.Base(name)
	data, ok := s.exports[name]
	if !ok {
		writeError(w, http.StatusNotFound, "no such export")
		return
	}
	download := strings.TrimSuffix(name, ".csv")
	if p := periodLabel(q.Get("period")); p != "" {
		download += "-" + p
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", download+".csv"))
	w.Write(data)
}

type scheduledExport struct {
	Title  string `json:"title"`
	Type   string `json:"type"`
	Period string `json:"period"`
	URL    string `json:"url"`
}

// scheduled lists the exports the back office pulls every month.
func (s *server) scheduled() []scheduledExport {
	out := []scheduledExport{}
	for _, e := range []struct{ title, kind string }{
		{"Supplier renewals", "suppliers"},
		{"Stock levels", "stock-levels"},
	} {
		if _, ok := s.exports[e.kind+".csv"]; !ok {
			continue
		}
		query := url.Values{"type": {e.kind}, "period": {"2025-11"}}.Encode()
		out = append(out, scheduledExport{Title: e.title, Type: e.kind, Period: "2025-11", URL: s.signer.link(query)})
	}
	return out
}
