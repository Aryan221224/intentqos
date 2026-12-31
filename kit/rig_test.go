//go:build testkit

package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"testing"
	"time"
)

// TestRig is no test of its own: the test network (testbed/rpmcheck.py) runs it at the server and at a laptop, so that the
// Test Kit's responsiveness measurement can be compared between setups.
func TestRig(t *testing.T) {
	secs, _ := time.ParseDuration(os.Getenv("IQ_RIG_SECONDS") + "s")
	switch os.Getenv("IQ_RIG") {
	case "serve":
		ls, err := startLab(context.Background(), 443, labUDPPort)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(os.Getenv("IQ_RIG_FILE"), []byte(ls.Fingerprint), 0o644); err != nil {
			t.Fatal(err)
		}
		time.Sleep(secs)
	case "ask":
		fp, err := os.ReadFile(os.Getenv("IQ_RIG_FILE"))
		if err != nil {
			t.Fatal(err)
		}
		base := "https://" + os.Getenv("IQ_RIG_SERVER") + "/rpm/"
		r := runRPM(context.Background(), base+"large", base+"small", base+"upload", string(fp), os.Getenv("IQ_RIG_UP") != "", secs,
			func(m string) { fmt.Println("#", m) })
		b, _ := json.Marshal(r)
		fmt.Println("RPM", string(b))
	default:
		t.Skip("only for testbed/rpmcheck.py")
	}
}
