package main

import (
	"bufio"
	"errors"
	"net"
	"os"
	"sync"
	"time"
)

// upstream keeps a fixed set of persistent connections to the origin and
// hands requests to them in turn.
type upstream struct {
	addr    string
	timeout time.Duration

	mu    sync.Mutex
	next  int
	slots []*slot
}

type slot struct {
	mu   sync.Mutex
	conn net.Conn
	br   *bufio.Reader
	bw   *bufio.Writer
	used time.Time
}

const idleLimit = 60 * time.Second

func newUpstream(addr string, size int, timeout time.Duration) *upstream {
	u := &upstream{addr: addr, timeout: timeout}
	for i := 0; i < size; i++ {
		u.slots = append(u.slots, &slot{})
	}
	return u
}

func (u *upstream) pick() *slot {
	u.mu.Lock()
	defer u.mu.Unlock()
	s := u.slots[u.next]
	u.next = (u.next + 1) % len(u.slots)
	return s
}

func (u *upstream) do(req *request) (*response, error) {
	s := u.pick()
	s.mu.Lock()
	defer s.mu.Unlock()

	reused := s.conn != nil && s.usable()
	if !reused {
		if err := s.dial(u.addr); err != nil {
			return nil, err
		}
	}
	resp, err := s.roundTrip(req, u.timeout)
	if err != nil && reused && retryable(err) {
		// the origin may have closed an idle connection; try once on a fresh one
		if err = s.dial(u.addr); err != nil {
			return nil, err
		}
		resp, err = s.roundTrip(req, u.timeout)
	}
	if err != nil {
		s.close()
		return nil, err
	}
	if resp.closes() {
		s.close()
	} else {
		s.used = time.Now()
	}
	return resp, nil
}

func (s *slot) dial(addr string) error {
	s.close()
	c, err := net.DialTimeout("tcp", addr, 3*time.Second)
	if err != nil {
		return err
	}
	s.conn, s.br, s.bw = c, bufio.NewReader(c), bufio.NewWriter(c)
	return nil
}

func (s *slot) close() {
	if s.conn != nil {
		s.conn.Close()
	}
	s.conn, s.br, s.bw = nil, nil, nil
}

// usable reports whether an idle connection can carry another request: it must
// not have been idle too long and must have nothing unread waiting on it.
func (s *slot) usable() bool {
	if time.Since(s.used) > idleLimit {
		return false
	}
	if s.br.Buffered() > 0 {
		return false
	}
	s.conn.SetReadDeadline(time.Now().Add(time.Millisecond))
	_, err := s.br.Peek(1)
	s.conn.SetReadDeadline(time.Time{})
	var ne net.Error
	return errors.As(err, &ne) && ne.Timeout()
}

func (s *slot) roundTrip(req *request, timeout time.Duration) (*response, error) {
	s.conn.SetDeadline(time.Now().Add(timeout))
	defer s.conn.SetDeadline(time.Time{})
	if err := req.writeTo(s.bw); err != nil {
		return nil, err
	}
	return readResponse(s.br, req.method)
}

func retryable(err error) bool {
	var ne net.Error
	if errors.As(err, &ne) && ne.Timeout() {
		return false
	}
	return !errors.Is(err, os.ErrDeadlineExceeded)
}
