//go:build router

package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The first setup of a router moves its home network, so this laptop, where the console usually runs as well, gets another
// address: the console is not where it was found a minute earlier (first-time setup, 30 December 2026).
func TestTheConsoleIsFoundAgainAfterTheNetworkMoved(t *testing.T) {
	now := ConsoleInfo{Service: "intentqos-console", Name: "laptop", IP: "192.168.50.167", HTTPS: "https://192.168.50.167:8443"}
	looks, d, a, w := 0, discover, lookAt, lookAgain
	defer func() { discover, lookAt, lookAgain = d, a, w }()
	lookAgain = 0
	lookAt = func(string) (*ConsoleInfo, error) {
		return nil, errors.New("no Operator Console at 192.168.1.244:8443: no route to host")
	}
	discover = func(time.Duration) []ConsoleInfo { // the laptop is still getting its new address at the first look
		if looks++; looks < 2 {
			return nil
		}
		return []ConsoleInfo{now}
	}
	if ci, err := resolveConsole("https://192.168.1.244:8443"); err != nil || ci.HTTPS != now.HTTPS {
		t.Fatalf("found %v, %v", ci, err)
	}
	discover = func(time.Duration) []ConsoleInfo { return nil }
	if _, err := resolveConsole("https://192.168.1.244:8443"); err == nil || !strings.Contains(err.Error(), "192.168.1.244") {
		t.Fatalf("no console anywhere must say where it was looked for: %v", err)
	}
}

func TestInstalledButNotPairedIsNotReady(t *testing.T) {
	if s, _ := outcome(""); s != "ready" {
		t.Fatal(s)
	}
	if s, m := outcome("no Operator Console found"); s != "failed" || !strings.Contains(m, "no Operator Console found") {
		t.Fatal(s, m)
	}
}

func TestRouterReady(t *testing.T) {
	f := map[string]string{"installed": "2.0.0", "build": "0123456789ab", "agent": "1", "controller": "https://192.168.8.20:8443"}
	if !routerReady(f, "2.0.0", "0123456789ab", "https://192.168.8.20:8443/") {
		t.Fatal("same version and console must be ready")
	}
	for _, b := range []string{"ba9876543210", ""} {
		if routerReady(f, "2.0.0", b, "https://192.168.8.20:8443/") {
			t.Fatal("a kit that was built again under the same number brings other files: the router must get them")
		}
	}
	f["installed"] = "1.9.0"
	if routerReady(f, "2.0.0", "0123456789ab", "https://192.168.8.20:8443") {
		t.Fatal("an older version must be updated")
	}
	f["installed"] = "2.0.0"
	f["controller"] = "https://10.0.0.5:8443"
	if routerReady(f, "2.0.0", "0123456789ab", "https://192.168.8.20:8443") {
		t.Fatal("a router paired with another console must be paired again")
	}
	if routerReady(map[string]string{"installed": "2.0.0", "build": "0123456789ab", "agent": "1", "controller": ""}, "2.0.0", "0123456789ab", "") {
		t.Fatal("no console found: not ready")
	}
}

func TestPayloadBuild(t *testing.T) {
	if len(routerPayload) > 0 { // (the checks on GitHub run without the built files: an empty one is in its place)
		if b := payloadBuild(); len(b) != 12 {
			t.Fatalf("this kit's own files have a stamp, not %q", b)
		}
	}
	defer func(b []byte) { routerPayload = b }(routerPayload)
	pack := func(files ...string) {
		var b bytes.Buffer
		z := gzip.NewWriter(&b)
		w := tar.NewWriter(z)
		for i := 0; i < len(files); i += 2 {
			w.WriteHeader(&tar.Header{Name: files[i], Mode: 0o644, Size: int64(len(files[i+1]))})
			w.Write([]byte(files[i+1]))
		}
		w.Close()
		z.Close()
		routerPayload = b.Bytes()
	}
	if pack("payload/install.sh", "#!/bin/sh", "payload/BUILD", "0123456789ab\n"); payloadBuild() != "0123456789ab" {
		t.Fatalf("read %q", payloadBuild())
	}
	if pack("payload/install.sh", "#!/bin/sh"); payloadBuild() != "" { // (a kit from before the stamp)
		t.Fatalf("made up %q", payloadBuild())
	}
}

func TestPreflight(t *testing.T) {
	if e := preflight(map[string]string{"python": "", "internet": "no"}); !strings.Contains(e, "no internet") {
		t.Fatalf("no internet: %q", e)
	}
	if e := preflight(map[string]string{"python": "3.11", "internet": "no"}); e != "" {
		t.Fatalf("python present needs nothing: %q", e)
	}
	if e := preflight(map[string]string{"python": "", "internet": "yes", "free_kb": "9000"}); !strings.Contains(e, "free space") {
		t.Fatalf("flash: %q", e)
	}
	if e := preflight(map[string]string{"python": "", "internet": "yes", "free_kb": "60000"}); e != "" {
		t.Fatalf("fine router: %q", e)
	}
}

func TestRememberedPassword(t *testing.T) {
	t.Setenv("INTENTQOS_HOME", t.TempDir())
	if _, ok := savedPassword("192.168.8.1"); ok {
		t.Fatal("nothing saved yet")
	}
	rememberPassword("192.168.8.1", "goodpass")
	if pw, ok := savedPassword("192.168.8.1"); !ok || pw != "goodpass" {
		t.Fatalf("got %q %v", pw, ok)
	}
	b, _ := protect([]byte("x"))
	if out, _ := unprotect(b); string(out) != "x" {
		t.Fatal("protect round trip")
	}
}

func TestFirmwareReason(t *testing.T) {
	cases := map[string]bool{"24.10.0-rc2": true, "SNAPSHOT": true, "24.10-SNAPSHOT": true, "19.07.10": true,
		"24.10.8": false, "25.12.6": false, "21.02.7": false, "23.05.5": false}
	for rel, want := range cases {
		if got := firmwareReason(map[string]string{"release": rel}) != ""; got != want {
			t.Errorf("%s: update needed = %v, want %v", rel, got, want)
		}
	}
	if firmwareReason(map[string]string{"release": "SNAPSHOT", "gl": "4.6.8"}) != "" {
		t.Error("GL.iNet firmware is updated from its own panel, not by Router Setup")
	}
}

func TestPickRelease(t *testing.T) {
	v := openwrtVersions{Stable: "25.12.6", OldStable: "24.10.8", List: []string{"25.12.6", "25.12.5", "25.12.0-rc5", "25.12.0",
		"24.10.8", "24.10.7", "24.10.0-rc2", "24.10.0", "23.05.6", "23.05.0", "19.07.10"}}
	for cur, want := range map[string]string{
		"24.10.0-rc2": "24.10.8", // an early OpenWrt One: newest of its own series, settings carry over
		"24.10.4":     "24.10.8", "25.12.0-rc5": "25.12.6", "23.05.2": "23.05.6",
		"SNAPSHOT": "25.12.6", "19.07.10": "25.12.6", "26.06.0-rc1": "25.12.6",
	} {
		if got := pickRelease(v, cur); got != want {
			t.Errorf("from %s: got %s, want %s", cur, got, want)
		}
	}
}

func TestFindImage(t *testing.T) {
	// trimmed from downloads.openwrt.org/releases/25.12.6/targets/mediatek/filogic/profiles.json
	var p profilesJSON
	_ = json.Unmarshal([]byte(`{"version_number":"25.12.6","target":"mediatek/filogic","profiles":{
	 "glinet_gl-mt3000":{"supported_devices":["glinet,gl-mt3000"],"images":[{"type":"sysupgrade","name":"gl.bin","sha256":"aa","filesystem":"squashfs"}]},
	 "openwrt_one":{"supported_devices":["openwrt,one"],"titles":[{"vendor":"OpenWrt","model":"One"}],"images":[
	  {"type":"kernel","name":"openwrt-25.12.6-mediatek-filogic-openwrt_one-initramfs.itb","sha256":"bb","filesystem":"initramfs"},
	  {"type":"factory.ubi","name":"openwrt-25.12.6-mediatek-filogic-openwrt_one-factory.ubi","sha256":"cc","filesystem":"squashfs"},
	  {"type":"sysupgrade","name":"openwrt-25.12.6-mediatek-filogic-openwrt_one-squashfs-sysupgrade.itb","sha256":"3a48d6","filesystem":"squashfs"}]}}}`), &p)
	name, sum, title, err := findImage(p, "openwrt,one")
	if err != nil || name != "openwrt-25.12.6-mediatek-filogic-openwrt_one-squashfs-sysupgrade.itb" || sum != "3a48d6" || title != "OpenWrt One" {
		t.Fatalf("got %q %q %q %v", name, sum, title, err)
	}
	if _, _, _, err := findImage(p, "unknown,board"); err == nil {
		t.Error("an unknown board must not get another board's firmware")
	}
	// armsr (the emulated router): one profile, no board list, the squashfs combined-efi image
	var a profilesJSON
	_ = json.Unmarshal([]byte(`{"version_number":"24.10.8","profiles":{"generic":{"supported_devices":[],"images":[
	  {"type":"rootfs","name":"sq-rootfs.img.gz","sha256":"1","filesystem":"squashfs"},
	  {"type":"combined-efi","name":"ext4-combined-efi.img.gz","sha256":"2","filesystem":"ext4"},
	  {"type":"combined-efi","name":"squashfs-combined-efi.img.gz","sha256":"3","filesystem":"squashfs"}]}}}`), &a)
	if name, _, _, err := findImage(a, "qemu-virt"); err != nil || name != "squashfs-combined-efi.img.gz" {
		t.Errorf("armsr: got %q %v", name, err)
	}
}

func TestLanConflict(t *testing.T) {
	f := map[string]string{"lan_ip": "192.168.1.1", "lan_mask": "24", "wan_ip": "192.168.1.37", "wan_mask": "24"}
	if got := lanConflict(f); got != "192.168.50.1/24" {
		t.Errorf("Airtel-style ISP router on 192.168.1.x: got %q", got)
	}
	f["wan_ip"] = "192.168.29.5" // JioFiber: no clash
	if got := lanConflict(f); got != "" {
		t.Errorf("no clash expected, got %q", got)
	}
	f = map[string]string{"lan_ip": "192.168.50.1", "lan_mask": "24", "wan_ip": "192.168.50.9", "wan_mask": "24"}
	if got := lanConflict(f); got != "192.168.60.1/24" {
		t.Errorf("WAN already on 192.168.50.x: got %q", got)
	}
	if got := lanConflict(map[string]string{"lan_ip": "192.168.1.1", "lan_mask": "24"}); got != "" {
		t.Errorf("no WAN address yet (cable out): got %q", got)
	}
	f = map[string]string{"lan_ip": "192.168.1.1", "lan_mask": "24", "wan_ip": "192.168.0.10", "wan_mask": "16"}
	if got := lanConflict(f); got != "192.168.50.1/24" && got != "10.50.0.1/24" {
		t.Errorf("a /16 WAN covering the LAN: got %q", got)
	}
}

func TestBoardName(t *testing.T) {
	if n := boardName(map[string]string{"board": "openwrt,one", "model": "OpenWrt One"}); n != "Banana Pi OpenWrt One" {
		t.Errorf("got %q", n)
	}
	if n := boardName(map[string]string{"board": "x,y", "model": "Some Router"}); n != "Some Router" {
		t.Errorf("got %q", n)
	}
}

func TestPreflightDNS(t *testing.T) {
	if msg := preflight(map[string]string{"internet": "yes", "dns": "no"}); !strings.Contains(msg, "DNS") {
		t.Errorf("a router without DNS must be named before the install: %q", msg)
	}
	if msg := preflight(map[string]string{"internet": "yes", "dns": "yes"}); msg != "" {
		t.Errorf("got %q", msg)
	}
}

// Some networks let no ping through (a company's guest Wi-Fi). The setup said "no internet" there and stopped.
func TestInternetWithoutPings(t *testing.T) {
	var line string
	for _, l := range strings.Split(factsScript, "\n") {
		if strings.Contains(l, "internet=yes") {
			line = l
		}
	}
	for _, c := range []struct{ ping, wget, want string }{{"0", "4", "yes"}, {"1", "0", "yes"}, {"1", "8", "yes"}, {"1", "4", "no"}, {"1", "1", "no"}} { // (8: a server answered, if only with "not found")
		d := t.TempDir()
		for name, code := range map[string]string{"ping": c.ping, "wget": c.wget} {
			if err := os.WriteFile(filepath.Join(d, name), []byte("#!/bin/sh\nexit "+code+"\n"), 0o755); err != nil {
				t.Fatal(err)
			}
		}
		cmd := exec.Command("/bin/sh", "-c", line)
		cmd.Env = []string{"PATH=" + d}
		out, err := cmd.CombinedOutput()
		if err != nil || strings.TrimSpace(string(out)) != "internet="+c.want {
			t.Errorf("ping %s, web %s: %q, want internet=%s (%v)", c.ping, c.wget, out, c.want, err)
		}
	}
}
