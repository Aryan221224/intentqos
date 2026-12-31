//go:build start

package main

import (
	"net"
	"net/http"
	"sync/atomic"
	"testing"
	"time"
)

// The phone is often plugged in after the minute and a half that this step waits. The list then went on saying "no phone", with the
// phone working as the router's backup line.
func TestThePhoneMayComeLate(t *testing.T) {
	t.Setenv("INTENTQOS_HOME", t.TempDir())
	ln, err := net.Listen("tcp", "127.0.0.77:8080")
	if err != nil {
		t.Skip(err)
	}
	var plugged atomic.Bool
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fo := map[string]any{"backup": nil}
		if plugged.Load() {
			fo["backup"] = map[string]any{"dev": "usb0", "gateway": "192.168.42.129"}
		}
		writeJSON(w, 200, map[string]any{"failover": fo})
	})}
	go func() { _ = srv.Serve(ln) }()
	defer srv.Close()
	f := newFlow(Settings{})
	state := func() string { return f.Steps[2].State }
	is := func() string { f.mu.Lock(); defer f.mu.Unlock(); return state() }
	f.lookForPhone("127.0.0.77", "", 10*time.Millisecond, 60*time.Millisecond)
	if is() != "warn" {
		t.Fatalf("without a phone the tests go on, and the list says so; it says %q", is())
	}
	time.Sleep(50 * time.Millisecond)
	if is() != "warn" {
		t.Fatalf("still no phone, but the list says %q", is())
	}
	plugged.Store(true)
	for t0 := time.Now(); is() != "done" && time.Since(t0) < 3*time.Second; time.Sleep(5 * time.Millisecond) {
	}
	if is() != "done" {
		t.Fatalf("the phone is the backup line now, but the list says %q", is())
	}
	g := newFlow(Settings{})
	g.lookForPhone("127.0.0.77", "", 10*time.Millisecond, 60*time.Millisecond)
	if g.Steps[2].State != "done" {
		t.Fatalf("a phone that is there from the start: %q", g.Steps[2].State)
	}
}
