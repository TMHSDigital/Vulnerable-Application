package main

import "testing"

func TestSignedLinkVerifies(t *testing.T) {
	s := newSigner()
	link := s.link("period=2025-11&type=suppliers")
	if !s.verify(link[len("/v1/exports?"):]) {
		t.Fatalf("link %q does not verify", link)
	}
}

func TestChangedQueryIsRefused(t *testing.T) {
	s := newSigner()
	link := s.link("period=2025-11&type=suppliers")[len("/v1/exports?"):]
	for _, q := range []string{
		"period=2025-12&type=suppliers" + link[len("period=2025-11&type=suppliers"):],
		"period=2025-11&type=suppliers",
		"period=2025-11&type=suppliers&sig=00",
	} {
		if s.verify(q) {
			t.Errorf("%q verified", q)
		}
	}
}

func TestPeriodLabel(t *testing.T) {
	if got := periodLabel("2025-11\"; x"); got != "2025-11" {
		t.Fatalf("periodLabel = %q", got)
	}
}

func TestStatusFor(t *testing.T) {
	for _, c := range []struct {
		stock, threshold int32
		want             string
	}{{0, 25, "out"}, {10, 25, "low"}, {25, 25, "low"}, {26, 25, "ok"}} {
		if got := statusFor(c.stock, c.threshold); got != c.want {
			t.Errorf("statusFor(%d, %d) = %q, want %q", c.stock, c.threshold, got, c.want)
		}
	}
}
