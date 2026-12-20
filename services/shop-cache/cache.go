package main

import (
	"strings"
	"sync"
	"time"
)

type entry struct {
	resp    *response
	expires time.Time
}

// store is a small in-memory response cache with a fixed time to live.
type store struct {
	mu      sync.Mutex
	ttl     time.Duration
	max     int
	entries map[string]entry
}

func newStore(ttl time.Duration, max int) *store {
	return &store{ttl: ttl, max: max, entries: map[string]entry{}}
}

func (s *store) get(key string) *response {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, ok := s.entries[key]
	if !ok {
		return nil
	}
	if time.Now().After(e.expires) {
		delete(s.entries, key)
		return nil
	}
	return e.resp
}

func (s *store) put(key string, resp *response) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if len(s.entries) >= s.max {
		now := time.Now()
		for k, e := range s.entries {
			if now.After(e.expires) {
				delete(s.entries, k)
			}
		}
		if len(s.entries) >= s.max {
			return
		}
	}
	s.entries[key] = entry{resp: resp, expires: time.Now().Add(s.ttl)}
}

// cacheableRequest: static files for everyone, other pages only for anonymous GETs so
// personal pages are never shared.
func cacheableRequest(req *request) bool {
	if req.method != "GET" {
		return false
	}
	if isStaticFile(req.target) {
		return true
	}
	return req.header.Get("Cookie") == "" && req.header.Get("Authorization") == ""
}

func isStaticFile(target string) bool {
	return strings.HasPrefix(target, "/static/") || target == "/favicon.ico"
}

func storable(resp *response) bool {
	if resp.status != 200 || resp.header.Get("Set-Cookie") != "" {
		return false
	}
	cc := strings.ToLower(resp.header.Get("Cache-Control"))
	return !strings.Contains(cc, "no-store") && !strings.Contains(cc, "private") &&
		!strings.Contains(cc, "no-cache")
}

func cacheKey(req *request) string {
	return req.target
}
