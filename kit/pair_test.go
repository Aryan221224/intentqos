package main

import (
	"bufio"
	"encoding/json"
	"io"
	"os/exec"
	"strings"
	"testing"
	"time"
)

type harness struct{ HTTPS, PIN string }

// startConsole runs a real Operator Console (tests/kit_console_harness.py) for the test.
func startConsole(t *testing.T) harness {
	t.Helper()
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 is needed to run the Operator Console side")
	}
	cmd := exec.Command(py, "../tests/kit_console_harness.py")
	in, _ := cmd.StdinPipe()
	out, _ := cmd.StdoutPipe()
	if err := cmd.Start(); err != nil {
		t.Skip(err)
	}
	t.Cleanup(func() { _ = in.Close(); _, _ = io.Copy(io.Discard, out); _ = cmd.Wait() })
	line := make(chan string, 1)
	go func() { s, _ := bufio.NewReader(out).ReadString('\n'); line <- s }()
	select {
	case s := <-line:
		var h struct {
			HTTPS string `json:"https"`
			PIN   string `json:"pin"`
		}
		if err := json.Unmarshal([]byte(s), &h); err != nil {
			t.Fatalf("console did not start: %q", s)
		}
		return harness{h.HTTPS, h.PIN}
	case <-time.After(30 * time.Second):
		t.Fatal("console did not start")
	}
	return harness{}
}

func TestPairWithTheRealConsole(t *testing.T) {
	h := startConsole(t)
	var tk struct {
		Token   string       `json:"token"`
		CA      string       `json:"ca_pem"`
		Routers []RouterInfo `json:"routers"`
	}
	req := map[string]any{"role": "testkit", "name": "Test Kit", "machine": "unit test"}
	if err := pairWithConsole(h.HTTPS, h.PIN[:3]+" "+h.PIN[3:], req, &tk); err != nil {
		t.Fatal(err)
	}
	if tk.Token == "" || !strings.Contains(tk.CA, "BEGIN CERTIFICATE") {
		t.Fatalf("answer %+v", tk)
	}
	// the CA we got through the proof is the one that signed the console: normal checked HTTPS works with it ...
	var routers []RouterInfo
	if err := callJSON(consoleClient(tk.CA), "GET", h.HTTPS+"/v1/kit/routers", tk.Token, nil, &routers); err != nil {
		t.Fatal(err)
	}
	// ... and without it there is no connection at all
	if err := callJSON(consoleClient(""), "GET", h.HTTPS+"/v1/kit/routers", tk.Token, nil, &routers); err == nil {
		t.Fatal("a console that was never paired was trusted")
	}
}

func TestPairWithAWrongPinFails(t *testing.T) {
	h := startConsole(t)
	err := pairWithConsole(h.HTTPS, "000000", map[string]any{"role": "testkit"}, &struct{}{})
	if err == nil || !strings.Contains(err.Error(), "wrong PIN") {
		t.Fatalf("err = %v", err)
	}
}
