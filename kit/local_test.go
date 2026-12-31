package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestLocalPagesRefuseForeignSites(t *testing.T) {
	h := localOnly(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }))
	ask := func(host, origin, site string) int {
		r := httptest.NewRequest("GET", "/api/profile", nil)
		r.RemoteAddr, r.Host = "127.0.0.1:5555", host
		if origin != "" {
			r.Header.Set("Origin", origin)
		}
		if site != "" {
			r.Header.Set("Sec-Fetch-Site", site)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w.Code
	}
	if ask("127.0.0.1:4000", "", "") != 200 || ask("127.0.0.1:4000", "http://127.0.0.1:4000", "same-origin") != 200 {
		t.Fatal("the program's own page is refused")
	}
	if ask("evil.example:4000", "", "") == 200 {
		t.Fatal("DNS rebinding: a foreign name for this computer is served")
	}
	if ask("127.0.0.1:4000", "", "cross-site") == 200 {
		t.Fatal("a cross-site request is served")
	}
	if ask("127.0.0.1:4000", "http://127.0.0.1:9999", "same-site") == 200 {
		t.Fatal("another local program's page is served")
	}
}

func TestFirewallOnlyOpensToTheLocalNetwork(t *testing.T) {
	for _, r := range firewallRules(8443, 8088, []string{`C:\a.exe`, `C:\b.exe`}) {
		if !strings.Contains(strings.Join(r, " "), "remoteip=localsubnet") {
			t.Fatalf("open to every network: %v", r)
		}
	}
}

func TestTestKeysAreRenewedBeforeTheyExpire(t *testing.T) {
	now := time.Unix(1_800_000_000, 0)
	k := func(d time.Duration) string { return "iqk1.test." + itoa(int(now.Add(d).Unix())) + ".aa" }
	for _, c := range []struct {
		key  string
		want bool
	}{{"", true}, {"ABCD-EFGH-JKMN-PQRS", false}, {k(6 * 24 * time.Hour), false}, {k(12 * time.Hour), true}, {k(-time.Hour), true}} {
		if got := needsRenewal(c.key, now); got != c.want {
			t.Errorf("needsRenewal(%q) = %v", c.key, got)
		}
	}
}
