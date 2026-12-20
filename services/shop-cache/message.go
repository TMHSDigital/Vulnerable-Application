package main

import (
	"bufio"
	"bytes"
	"errors"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/textproto"
	"strconv"
	"strings"
)

const maxBody = 8 << 20

var errTooLarge = errors.New("message body too large")

// request is one client request as read off the wire. Bodies are kept as
// received so they can be passed upstream without re-encoding.
type request struct {
	method string
	target string
	proto  string
	header http.Header
	body   []byte
}

type response struct {
	proto  string
	status int
	reason string
	header http.Header
	body   []byte
}

// Hop-by-hop headers are never forwarded (RFC 9110 7.6.1).
var hopHeaders = []string{
	"Connection", "Keep-Alive", "Proxy-Connection", "Proxy-Authenticate",
	"Proxy-Authorization", "Te", "Trailer", "Upgrade",
}

func readHeader(br *bufio.Reader) (http.Header, error) {
	h, err := textproto.NewReader(br).ReadMIMEHeader()
	if err != nil && !(err == io.EOF && len(h) > 0) {
		return nil, err
	}
	return http.Header(h), nil
}

func readRequest(br *bufio.Reader) (*request, error) {
	line, err := textproto.NewReader(br).ReadLine()
	if err != nil {
		return nil, err
	}
	parts := strings.SplitN(line, " ", 3)
	if len(parts) != 3 || !strings.HasPrefix(parts[2], "HTTP/1.") {
		return nil, fmt.Errorf("malformed request line %q", line)
	}
	req := &request{method: parts[0], target: parts[1], proto: parts[2]}
	if req.header, err = readHeader(br); err != nil {
		return nil, err
	}
	req.body, err = readRequestBody(br, req.header)
	return req, err
}

func readRequestBody(br *bufio.Reader, h http.Header) ([]byte, error) {
	if cl := h.Get("Content-Length"); cl != "" {
		n, err := strconv.ParseInt(strings.TrimSpace(cl), 10, 64)
		if err != nil || n < 0 {
			return nil, fmt.Errorf("bad Content-Length %q", cl)
		}
		if n > maxBody {
			return nil, errTooLarge
		}
		body := make([]byte, n)
		_, err = io.ReadFull(br, body)
		return body, err
	}
	if isChunked(h) {
		var raw bytes.Buffer
		_, err := readChunked(br, &raw, nil)
		return raw.Bytes(), err
	}
	return nil, nil
}

func isChunked(h http.Header) bool {
	te := strings.ToLower(h.Get("Transfer-Encoding"))
	return strings.HasSuffix(strings.TrimSpace(te), "chunked")
}

// readChunked reads one chunked body. The raw framing is copied to raw (when not
// nil) and the decoded payload to data (when not nil).
func readChunked(br *bufio.Reader, raw, data *bytes.Buffer) (int, error) {
	total := 0
	tp := textproto.NewReader(br)
	for {
		line, err := br.ReadString('\n')
		if err != nil {
			return total, err
		}
		if raw != nil {
			raw.WriteString(line)
		}
		size := strings.TrimSpace(line)
		if i := strings.IndexByte(size, ';'); i >= 0 {
			size = size[:i]
		}
		n, err := strconv.ParseInt(size, 16, 64)
		if err != nil || n < 0 {
			return total, fmt.Errorf("bad chunk size %q", size)
		}
		if n == 0 {
			// trailer section, ended by an empty line
			for {
				t, err := tp.ReadLine()
				if err != nil {
					return total, err
				}
				if raw != nil {
					raw.WriteString(t + "\r\n")
				}
				if t == "" {
					return total, nil
				}
			}
		}
		total += int(n)
		if total > maxBody {
			return total, errTooLarge
		}
		chunk := make([]byte, n+2)
		if _, err := io.ReadFull(br, chunk); err != nil {
			return total, err
		}
		if raw != nil {
			raw.Write(chunk)
		}
		if data != nil {
			data.Write(chunk[:n])
		}
	}
}

// upstreamHeader prepares the request headers for the origin.
func (r *request) upstreamHeader() http.Header {
	out := r.header.Clone()
	for _, name := range strings.Split(out.Get("Connection"), ",") {
		if name = strings.TrimSpace(name); name != "" {
			out.Del(name)
		}
	}
	for _, name := range hopHeaders {
		out.Del(name)
	}
	if out.Get("Transfer-Encoding") != "" {
		out.Del("Content-Length")
	}
	return out
}

func (r *request) writeTo(w *bufio.Writer) error {
	fmt.Fprintf(w, "%s %s HTTP/1.1\r\n", r.method, r.target)
	if err := r.upstreamHeader().Write(w); err != nil {
		return err
	}
	w.WriteString("\r\n")
	w.Write(r.body)
	return w.Flush()
}

// wantsClose reports whether the client asked to end the connection after this exchange.
func (r *request) wantsClose() bool {
	c := strings.ToLower(r.header.Get("Connection"))
	if r.proto == "HTTP/1.0" {
		return !strings.Contains(c, "keep-alive")
	}
	return strings.Contains(c, "close")
}

func readResponse(br *bufio.Reader, method string) (*response, error) {
	line, err := textproto.NewReader(br).ReadLine()
	if err != nil {
		return nil, err
	}
	parts := strings.SplitN(line, " ", 3)
	if len(parts) < 2 {
		return nil, fmt.Errorf("malformed status line %q", line)
	}
	status, err := strconv.Atoi(parts[1])
	if err != nil {
		return nil, fmt.Errorf("malformed status line %q", line)
	}
	resp := &response{proto: parts[0], status: status}
	if len(parts) == 3 {
		resp.reason = parts[2]
	}
	if resp.header, err = readHeader(br); err != nil {
		return nil, err
	}
	if method == "HEAD" || status/100 == 1 || status == 204 || status == 304 {
		return resp, nil
	}
	switch {
	case isChunked(resp.header):
		var data bytes.Buffer
		if _, err := readChunked(br, nil, &data); err != nil {
			return nil, err
		}
		resp.body = data.Bytes()
	case resp.header.Get("Content-Length") != "":
		n, err := strconv.ParseInt(resp.header.Get("Content-Length"), 10, 64)
		if err != nil || n < 0 || n > maxBody {
			return nil, fmt.Errorf("bad upstream Content-Length")
		}
		resp.body = make([]byte, n)
		if _, err := io.ReadFull(br, resp.body); err != nil {
			return nil, err
		}
	default:
		resp.body, err = io.ReadAll(io.LimitReader(br, maxBody))
		if err != nil {
			return nil, err
		}
		resp.header.Set("Connection", "close")
	}
	return resp, nil
}

func (r *response) closes() bool {
	return strings.Contains(strings.ToLower(r.header.Get("Connection")), "close")
}

func (r *response) writeTo(w *bufio.Writer, cacheState string, keepAlive bool) error {
	out := r.header.Clone()
	for _, name := range hopHeaders {
		out.Del(name)
	}
	out.Del("Transfer-Encoding")
	out.Set("Content-Length", strconv.Itoa(len(r.body)))
	out.Set("X-Cache", cacheState)
	if !keepAlive {
		out.Set("Connection", "close")
	}
	reason := r.reason
	if reason == "" {
		reason = http.StatusText(r.status)
	}
	fmt.Fprintf(w, "HTTP/1.1 %d %s\r\n", r.status, reason)
	if err := out.Write(w); err != nil {
		return err
	}
	w.WriteString("\r\n")
	w.Write(r.body)
	return w.Flush()
}

const footer = "Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network."

// plainResponse is a page shop-cache answers itself (bad requests, origin errors).
func plainResponse(status int, text string) *response {
	h := http.Header{}
	h.Set("Content-Type", "text/html; charset=utf-8")
	h.Set("Cache-Control", "no-store")
	title := http.StatusText(status)
	page := fmt.Sprintf("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>%d %s</title></head>\n"+
		"<body>\n<h1>%s</h1>\n<p>%s</p>\n<footer><p>%s</p></footer>\n</body></html>\n",
		status, html.EscapeString(title), html.EscapeString(title), html.EscapeString(text), footer)
	return &response{status: status, header: h, body: []byte(page)}
}
