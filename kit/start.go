//go:build start

// IntentQoS Start: the one double-click on the operator laptop. It brings the bench up in order, each program in
// its own window: the Operator Console, then Router Setup (installs or confirms IntentQoS on the router and pairs
// it), then a check of the router's 4G backup line (an Android phone on the router's USB port), then the Test Kit,
// which runs the tests by itself in hands-off mode. A checklist window shows where it is and what, if anything,
// a person has to do.
package main

import (
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

const partTitle = "IntentQoS Start"

// guardAddr is held while IntentQoS Start runs: a second double-click opens the first one's window instead.
const guardAddr = "127.0.0.1:47819"

var siblingNames = map[string][2]string{ // part -> Windows file name, Linux file name
	"console": {"IntentQoS Operator Console.exe", "intentqos-console"},
	"router":  {"IntentQoS Router Setup.exe", "intentqos-router-setup"},
	"testkit": {"IntentQoS Test Kit.exe", "intentqos-testkit"},
}

type step struct {
	ID     string `json:"id"`
	Title  string `json:"title"`
	State  string `json:"state"` // waiting | working | done | warn | failed | todo
	Detail string `json:"detail"`
}

type flow struct {
	mu      sync.Mutex
	Steps   []step `json:"steps"`
	Done    bool   `json:"done"`
	Failed  bool   `json:"failed"`
	Running bool   `json:"running"`
	set     Settings
}

func (f *flow) update(id, state, detail string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	for i := range f.Steps {
		if f.Steps[i].ID == id {
			f.Steps[i].State, f.Steps[i].Detail = state, detail
		}
	}
	logf("step %s: %s: %s", id, state, detail)
}

func (f *flow) snapshot() map[string]any {
	f.mu.Lock()
	defer f.mu.Unlock()
	st := append([]step(nil), f.Steps...)
	return map[string]any{"steps": st, "done": f.Done, "failed": f.Failed, "running": f.Running}
}

func newFlow(set Settings) *flow {
	wifi := "the router's Wi-Fi"
	if set.WifiName != "" {
		wifi = "the Wi-Fi \"" + set.WifiName + "\""
	}
	return &flow{set: set, Steps: []step{
		{ID: "console", Title: "Operator Console", State: "waiting"},
		{ID: "router", Title: "Router: IntentQoS installed and paired", State: "waiting"},
		{ID: "backup", Title: "4G backup: the phone on the router's USB port", State: "waiting"},
		{ID: "phone", Title: "Household app on Phone A", State: "todo",
			Detail: "On Phone A: join " + wifi + ", scan the QR code on the Operator Console window, then Add to Home screen."},
		{ID: "tests", Title: "Tests: IntentQoS off, then on, then the fibre → 4G failover", State: "waiting"},
	}}
}

func siblingPath(part string) (string, error) {
	exe, err := os.Executable()
	if err != nil {
		return "", err
	}
	n := siblingNames[part][1]
	if runtime.GOOS == "windows" {
		n = siblingNames[part][0]
	}
	p := filepath.Join(filepath.Dir(exe), n)
	if _, err := os.Stat(p); err != nil {
		return "", fmt.Errorf("%s is missing next to IntentQoS Start: copy the whole kit folder to this laptop", n)
	}
	return p, nil
}

func launch(part string) error {
	p, err := siblingPath(part)
	if err != nil {
		return err
	}
	cmd := exec.Command(p)
	cmd.Dir = filepath.Dir(p)
	if err := cmd.Start(); err != nil {
		return fmt.Errorf("could not start %s: %v", filepath.Base(p), err)
	}
	logf("started %s (pid %d)", filepath.Base(p), cmd.Process.Pid)
	go func() { _ = cmd.Wait() }()
	return nil
}

func listening(addr string) bool {
	c, err := net.DialTimeout("tcp", addr, 700*time.Millisecond)
	if err != nil {
		return false
	}
	_ = c.Close()
	return true
}

// routerKey finds the router key Router Setup saved on this laptop for this router address.
func routerKey(ip string) string {
	for _, r := range loadProfile().Routers {
		if r.LanIP == ip {
			return r.Key
		}
	}
	return ""
}

// backupLine asks the router about its 4G backup line: (present, device, error).
func backupLine(ip, key string) (bool, string, error) {
	var st map[string]any
	c := &http.Client{Timeout: 6 * time.Second, Transport: &http.Transport{Proxy: nil}}
	if err := callRouter(c, "GET", "http://"+ip+":8080/api/state", key, nil, &st); err != nil {
		return false, "", err
	}
	fo, _ := st["failover"].(map[string]any)
	if fo == nil {
		return false, "", errors.New("the router runs an IntentQoS without failover: run Router Setup to update it")
	}
	b, _ := fo["backup"].(map[string]any)
	if b == nil {
		return false, "", nil
	}
	dev, _ := b["dev"].(string)
	return true, dev, nil
}

func (f *flow) fail(id, detail string) {
	f.update(id, "failed", detail)
	f.mu.Lock()
	f.Failed, f.Running = true, false
	f.mu.Unlock()
}

func (f *flow) state(id string) string {
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, s := range f.Steps {
		if s.ID == id {
			return s.State
		}
	}
	return ""
}

// lookForPhone waits until the phone is the router's backup line. After `most` the tests go on without it, and this looks on: the
// phone may be plugged in late.
func (f *flow) lookForPhone(ip, key string, every, most time.Duration) {
	const hint = "Plug Phone B into the router's USB-A port and turn on USB tethering (Settings › Hotspot & tethering). Keep Phone B off Wi-Fi."
	look := func() error {
		ok, dev, err := backupLine(ip, key)
		if err == nil && ok {
			f.update("backup", "done", "the phone's 4G is the router's backup line ("+dev+"); failover is automatic")
		}
		return err
	}
	for t0 := time.Now(); ip != "" && time.Since(t0) < most; time.Sleep(every) {
		if err := look(); err != nil {
			logf("router state: %v", err)
			f.update("backup", "working", "waiting for the router to answer…")
		} else if f.state("backup") == "done" {
			return
		} else {
			f.update("backup", "working", hint)
		}
	}
	f.update("backup", "warn", "no phone on the router's USB port: the tests run, but the failover test will wait for a cable move. "+hint)
	go func() {
		for ip != "" && f.state("backup") == "warn" {
			time.Sleep(every)
			_ = look()
		}
	}()
}

// run brings the bench up, from the first step that is not done (so "Try again" picks up where it stopped).
func (f *flow) run() {
	f.mu.Lock()
	if f.Running {
		f.mu.Unlock()
		return
	}
	f.Running, f.Failed = true, false
	f.mu.Unlock()

	// 1. the Operator Console (its HTTPS port answers once it is ready)
	if f.state("console") != "done" {
		if listening("127.0.0.1:8443") {
			f.update("console", "done", "already running on this laptop")
		} else {
			if err := launch("console"); err != nil {
				f.fail("console", err.Error())
				return
			}
			f.update("console", "working", "starting (about half a minute the first time)")
			ok := false
			for t0 := time.Now(); time.Since(t0) < 3*time.Minute; time.Sleep(time.Second) {
				if listening("127.0.0.1:8443") {
					ok = true
					break
				}
			}
			if !ok {
				f.fail("console", "the Operator Console did not start within 3 minutes: look at its window, then press Try again")
				return
			}
			f.update("console", "done", "ready")
		}
	}

	// 2. Router Setup: installs IntentQoS or confirms it is already there, and pairs it with the console
	routerIP := ""
	if s, ok := readStatus("router-setup"); ok {
		routerIP = s.Router
	}
	if f.state("router") != "done" {
		t0 := float64(time.Now().UnixNano())/1e9 - 1
		if err := launch("router"); err != nil {
			f.fail("router", err.Error())
			return
		}
		f.update("router", "working", "Router Setup is finding the router (a new router: a few minutes; a firmware update: about 10)")
		deadline := time.Now().Add(25 * time.Minute)
		for {
			if time.Now().After(deadline) {
				f.fail("router", "Router Setup did not finish within 25 minutes: look at its window, then press Try again")
				return
			}
			if s, ok := readStatus("router-setup"); ok && s.T >= t0 {
				if s.State == "ready" {
					f.mu.Lock()
					f.Failed = false
					f.mu.Unlock()
					routerIP = s.Router
					f.update("router", "done", "ready"+strings.TrimSuffix(" at "+routerIP, " at "))
					break
				}
				if s.State == "failed" && f.state("router") != "failed" {
					// keep watching: once it is fixed in the Router Setup window (or Router Setup tries again), this
					// list carries on by itself
					f.update("router", "failed", s.Message+". Fix it in the Router Setup window (it says how): this list carries on by itself once Router Setup is done")
					f.mu.Lock()
					f.Failed = true
					f.mu.Unlock()
				}
			}
			time.Sleep(time.Second)
		}
	}

	// 3. the 4G backup line (not blocking: a minute to plug the phone in, then the tests go on without it)
	if f.state("backup") != "done" {
		f.lookForPhone(routerIP, routerKey(routerIP), 3*time.Second, 90*time.Second)
	}

	// 4. the Test Kit: runs everything by itself in hands-off mode
	if f.state("tests") != "done" {
		if err := launch("testkit"); err != nil {
			f.fail("tests", err.Error())
			return
		}
		if f.set.Auto {
			f.update("tests", "done", "running in the Test Kit window: each test with IntentQoS off, then on, then the failover test; the report opens at the end")
		} else {
			f.update("tests", "done", "the Test Kit window is open: press Run tests there (auto = yes in the kit settings file makes it start by itself)")
		}
	}
	f.mu.Lock()
	f.Done, f.Running = true, false
	f.mu.Unlock()
}

func runPart(args []string) {
	setupLog("start")
	if ln, err := net.Listen("tcp", guardAddr); err != nil {
		openWindow("http://"+guardAddr+"/", "start", 760, 720) // already running: show its window
		return
	} else {
		defer ln.Close()
		app := newApp()
		f := newFlow(loadSettings())
		app.Mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			_, _ = w.Write(webFile("start.html"))
		})
		app.Mux.HandleFunc("/api/state", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, 200, f.snapshot()) })
		app.Mux.HandleFunc("/api/retry", func(w http.ResponseWriter, r *http.Request) {
			f.mu.Lock()
			watching := f.Running && f.Failed // the router step, still watching Router Setup: bring its window back
			f.mu.Unlock()
			if watching {
				go func() { _ = launch("router") }()
			} else {
				go f.run()
			}
			writeJSON(w, 200, map[string]any{"ok": true})
		})
		url, err := app.Serve()
		if err != nil {
			msgBox(partTitle, err.Error())
			return
		}
		// the guard port only sends a second double-click to this window
		go func() {
			_ = http.Serve(ln, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				http.Redirect(w, r, url, http.StatusFound)
			}))
		}()
		logf("%s %s starting (%s/%s)", partTitle, version, runtime.GOOS, runtime.GOARCH)
		go f.run()
		openWindow(url, "start", 760, 720)
		app.WaitClosed(20 * time.Second)
	}
}
