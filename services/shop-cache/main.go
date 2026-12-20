// shop-cache is the caching front end of the Northgate web shop. It speaks
// HTTP/1.1 to clients, answers anonymous GETs from memory for a short while and
// passes everything else to the shop over a few persistent connections.
package main

import (
	"bufio"
	"errors"
	"flag"
	"io"
	"log"
	"net"
	"os"
	"strconv"
	"time"
)

func env(name, def string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return def
}

func main() {
	check := flag.Bool("check", false, "probe the local listener and exit (container health check)")
	flag.Parse()

	listen := env("LISTEN", ":8080")
	if *check {
		os.Exit(probe(listen))
	}
	ttl, err := time.ParseDuration(env("CACHE_TTL", "30s"))
	if err != nil {
		log.Fatalf("CACHE_TTL: %v", err)
	}
	size, err := strconv.Atoi(env("UPSTREAM_CONNS", "4"))
	if err != nil || size < 1 {
		log.Fatalf("UPSTREAM_CONNS must be a positive number")
	}
	p := &proxy{
		origin: newUpstream(env("UPSTREAM", "shop:3000"), size, 30*time.Second),
		cache:  newStore(ttl, 2000),
	}
	ln, err := net.Listen("tcp", listen)
	if err != nil {
		log.Fatal(err)
	}
	log.Printf("shop-cache listening on %s, origin %s", listen, p.origin.addr)
	for {
		c, err := ln.Accept()
		if err != nil {
			log.Printf("accept: %v", err)
			continue
		}
		go p.serve(c)
	}
}

type proxy struct {
	origin *upstream
	cache  *store
}

func (p *proxy) serve(c net.Conn) {
	defer c.Close()
	br, bw := bufio.NewReader(c), bufio.NewWriter(c)
	for {
		c.SetReadDeadline(time.Now().Add(30 * time.Second))
		req, err := readRequest(br)
		if err != nil {
			if !errors.Is(err, io.EOF) && !isTimeout(err) {
				status := 400
				if errors.Is(err, errTooLarge) {
					status = 413
				}
				plainResponse(status, "bad request").writeTo(bw, "MISS", false)
			}
			return
		}
		c.SetReadDeadline(time.Time{})
		keep := !req.wantsClose()
		resp, state := p.handle(req)
		if resp.closes() {
			keep = false
		}
		if err := resp.writeTo(bw, state, keep); err != nil || !keep {
			return
		}
	}
}

func (p *proxy) handle(req *request) (*response, string) {
	cacheable := cacheableRequest(req)
	if cacheable {
		if hit := p.cache.get(cacheKey(req)); hit != nil {
			return hit, "HIT"
		}
	}
	resp, err := p.origin.do(req)
	if err != nil {
		log.Printf("%s %s: %v", req.method, req.target, err)
		if isTimeout(err) {
			return plainResponse(504, "upstream timed out"), "MISS"
		}
		return plainResponse(502, "upstream unavailable"), "MISS"
	}
	if cacheable && storable(resp) {
		p.cache.put(cacheKey(req), resp)
	}
	return resp, "MISS"
}

func isTimeout(err error) bool {
	var ne net.Error
	return errors.As(err, &ne) && ne.Timeout()
}

func probe(listen string) int {
	_, port, err := net.SplitHostPort(listen)
	if err != nil {
		return 1
	}
	c, err := net.DialTimeout("tcp", "127.0.0.1:"+port, 2*time.Second)
	if err != nil {
		return 1
	}
	c.Close()
	return 0
}
