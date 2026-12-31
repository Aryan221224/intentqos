//go:build router

// Router Setup for the reference router and for new OpenWrt routers in general: recognising the board, the
// first-time settings a new router needs (admin password, Wi-Fi, a home network that does not clash with the
// ISP router's), and a one-click update of the router's firmware to the current OpenWrt release when the
// firmware it shipped with cannot install IntentQoS (early Banana Pi OpenWrt One units came with 24.10.0-rc2,
// whose package feed has no kernel modules).
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"
)

// boards Router Setup knows by name (the board name OpenWrt reports in /tmp/sysinfo/board_name)
var boards = map[string]struct{ Name, Note string }{
	"openwrt,one":      {"Banana Pi OpenWrt One", "IntentQoS's reference router: MediaTek MT7981B (2 x Cortex-A53), 1 GB, Wi-Fi 6, 2.5G WAN"},
	"glinet,gl-mt3000": {"GL.iNet GL-MT3000 (Beryl AX)", "MediaTek MT7981B, 512 MB"},
	"cudy,wr3000-v1":   {"Cudy WR3000", "MediaTek MT7981B, 256 MB"},
}

// boardName is the friendly name for a board, or the model OpenWrt reports.
func boardName(f map[string]string) string {
	if b, ok := boards[f["board"]]; ok {
		return b.Name
	}
	return f["model"]
}

// ------------------------------------------------------------------ home network vs. the ISP router's

// lanCandidates are the home networks Router Setup moves the router to when its own clashes with the WAN side.
var lanCandidates = []string{"192.168.50.1/24", "192.168.60.1/24", "10.50.0.1/24"}

func ipNet(ip, mask string) *net.IPNet {
	m, err := strconv.Atoi(mask)
	if err != nil || m <= 0 || m > 32 {
		m = 24
	}
	_, n, err := net.ParseCIDR(ip + "/" + strconv.Itoa(m))
	if err != nil {
		return nil
	}
	return n
}

func overlaps(a, b *net.IPNet) bool { return a.Contains(b.IP) || b.Contains(a.IP) }

// lanConflict: the router's WAN address is inside its own home network (a new OpenWrt router is 192.168.1.1/24,
// and so are many ISP routers in India), so it cannot route to the internet. Returns the network to move the
// router's home network to ("192.168.50.1/24"), or "" when there is no clash.
func lanConflict(f map[string]string) string {
	wan, lan := ipNet(f["wan_ip"], f["wan_mask"]), ipNet(f["lan_ip"], f["lan_mask"])
	if wan == nil || lan == nil || !overlaps(wan, lan) {
		return ""
	}
	for _, c := range lanCandidates {
		_, n, _ := net.ParseCIDR(c)
		if !overlaps(n, wan) {
			return c
		}
	}
	return ""
}

// dnsAlive starts the router's DNS and address service again when it is gone. When a setting changes, OpenWrt restarts it and at once
// sends it a signal, of which it dies while it is still starting; after the sixth time within an hour it stays away, and this laptop
// would get no new address. (From the installation on the installer looks after it.)
const dnsAlive = `pidof dnsmasq || ! /etc/init.d/dnsmasq enabled || /etc/init.d/dnsmasq restart`

// moveLAN gives the router's home network a new address and restarts its network. The SSH session, the laptop's
// address and its Wi-Fi drop for a few seconds; the caller finds the router again at the new address.
func moveLAN(c *ssh.Client, cidr string) error {
	ip, _, _ := strings.Cut(cidr, "/")
	cmd := fmt.Sprintf(`set -e
cur=$(uci -q get network.lan.ipaddr)
case "$cur" in
  */*) uci set network.lan.ipaddr=%s ;;
  *) uci set network.lan.ipaddr=%s; uci set network.lan.netmask=255.255.255.0 ;;
esac
uci commit network
( sleep 2; /etc/init.d/network restart || true; sleep 9; %s ) >/dev/null 2>&1 </dev/null &
echo moved`, shq(cidr), shq(ip), dnsAlive)
	out, err := sshRun(c, cmd)
	if err != nil || !strings.Contains(out, "moved") {
		return fmt.Errorf("could not change the router's home network: %v %s", err, lastLine(out))
	}
	return nil
}

// renewAddress asks this laptop for a new address after the router's home network moved (best effort: the link
// drop on the router's restart does this by itself; this only makes it quicker).
func renewAddress() {
	if runtime.GOOS == "windows" {
		_ = exec.Command("ipconfig", "/renew").Run()
	}
}

// waitRouterAt waits until the router answers SSH at ip.
func waitRouterAt(ip string, limit time.Duration) bool {
	deadline := time.Now().Add(limit)
	for time.Now().Before(deadline) {
		if tcpOpen(ip, 22) {
			return true
		}
		time.Sleep(2 * time.Second)
	}
	return false
}

// ------------------------------------------------------------------ admin password

// setRootPassword sets the router's root password (used when a new router has none).
func setRootPassword(c *ssh.Client, pw string) error {
	if pw == "" || strings.ContainsAny(pw, "\n\r") {
		return errors.New("empty or multi-line password")
	}
	s, err := c.NewSession()
	if err != nil {
		return err
	}
	defer s.Close()
	s.Stdin = strings.NewReader(pw + "\n" + pw + "\n")
	out, err := s.CombinedOutput("passwd root")
	if err != nil {
		return fmt.Errorf("passwd: %v %s", err, lastLine(string(out)))
	}
	return nil
}

// ------------------------------------------------------------------ firmware

// firmwareReason says why this router's firmware should be updated before installing ("" when it is fine).
func firmwareReason(f map[string]string) string {
	if f["gl"] != "" {
		return "" // GL.iNet's own firmware: updated from its admin panel, not here
	}
	rel := f["release"]
	switch {
	case rel == "":
		return ""
	case strings.Contains(strings.ToUpper(rel), "SNAPSHOT"):
		return "it runs a development snapshot of OpenWrt, whose kernel modules disappear from the package feed within days"
	case strings.Contains(rel, "-rc"):
		return "it runs a release candidate (" + rel + "), not a release: the package feeds of early release candidates " +
			"lost their kernel modules (early Banana Pi OpenWrt One units shipped with 24.10.0-rc2)"
	}
	if v := verNums(rel); len(v) >= 2 && (v[0] < 21 || (v[0] == 21 && v[1] < 2)) {
		return "OpenWrt " + rel + " is older than 21.02, the oldest release IntentQoS supports"
	}
	return ""
}

func verNums(v string) []int {
	var out []int
	for _, p := range strings.Split(strings.SplitN(v, "-", 2)[0], ".") {
		n, err := strconv.Atoi(p)
		if err != nil {
			return nil
		}
		out = append(out, n)
	}
	return out
}

func verLess(a, b string) bool {
	x, y := verNums(a), verNums(b)
	for i := 0; i < len(x) && i < len(y); i++ {
		if x[i] != y[i] {
			return x[i] < y[i]
		}
	}
	return len(x) < len(y)
}

type openwrtVersions struct {
	Stable    string   `json:"stable_version"`
	OldStable string   `json:"oldstable_version"`
	List      []string `json:"versions_list"`
}

// pickRelease is the release to update to: the newest release of the series the router runs (24.10.0-rc2 ->
// 24.10.8, the safest step, settings carry over as they are), or the current stable release for a snapshot,
// a series with no release, or a series too old to support.
func pickRelease(v openwrtVersions, current string) string {
	cur := verNums(current)
	if len(cur) >= 2 && !(cur[0] < 21 || (cur[0] == 21 && cur[1] < 2)) {
		series := fmt.Sprintf("%d.%02d.", cur[0], cur[1])
		best := ""
		for _, r := range v.List {
			if strings.HasPrefix(r, series) && !strings.Contains(r, "-") && (best == "" || verLess(best, r)) {
				best = r
			}
		}
		if best != "" {
			return best
		}
	}
	return v.Stable
}

type profilesJSON struct {
	Version  string `json:"version_number"`
	Target   string `json:"target"`
	Profiles map[string]struct {
		Supported []string `json:"supported_devices"`
		Titles    []struct {
			Vendor string `json:"vendor"`
			Model  string `json:"model"`
		} `json:"titles"`
		Images []struct {
			Type       string `json:"type"`
			Name       string `json:"name"`
			SHA256     string `json:"sha256"`
			Filesystem string `json:"filesystem"`
		} `json:"images"`
	} `json:"profiles"`
}

// findImage picks the sysupgrade image for a board from a release's profiles.json.
func findImage(p profilesJSON, board string) (name, sum, title string, err error) {
	key := ""
	for k, pr := range p.Profiles {
		for _, d := range pr.Supported {
			if d == board {
				key = k
			}
		}
	}
	if key == "" {
		if _, ok := p.Profiles[strings.ReplaceAll(board, ",", "_")]; ok {
			key = strings.ReplaceAll(board, ",", "_")
		} else if len(p.Profiles) == 1 {
			for k := range p.Profiles {
				key = k
			}
		}
	}
	pr, ok := p.Profiles[key]
	if !ok {
		return "", "", "", fmt.Errorf("OpenWrt %s has no firmware for this board (%s)", p.Version, board)
	}
	if len(pr.Titles) > 0 {
		title = strings.TrimSpace(pr.Titles[0].Vendor + " " + pr.Titles[0].Model)
	}
	rank := func(t, fs string) int {
		r := map[string]int{"sysupgrade": 4, "combined-efi": 3, "combined": 2}[t]
		if fs == "squashfs" {
			r += 10
		}
		return r
	}
	best := -1
	for _, im := range pr.Images {
		if r := rank(im.Type, im.Filesystem); r%10 > 0 && r > best {
			best, name, sum = r, im.Name, im.SHA256
		}
	}
	if name == "" {
		return "", "", "", fmt.Errorf("OpenWrt %s lists no upgrade image for this board (%s)", p.Version, board)
	}
	return name, sum, title, nil
}

type fwPlan struct {
	Current string `json:"current"`
	Version string `json:"version"`
	Board   string `json:"board"`
	Title   string `json:"title"`
	Image   string `json:"image"`
	URL     string `json:"url"`
	SHA256  string `json:"sha256"`
	Reason  string `json:"reason"`
}

// openwrtDownloads is where firmware comes from; INTENTQOS_OPENWRT_MIRROR points it at a mirror (an offline lab).
var openwrtDownloads = func() string {
	if m := strings.TrimRight(os.Getenv("INTENTQOS_OPENWRT_MIRROR"), "/"); m != "" {
		return m
	}
	return "https://downloads.openwrt.org"
}()

var httpc = &http.Client{Timeout: 5 * time.Minute}

func getJSON(url string, v any) error {
	r, err := httpc.Get(url)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return fmt.Errorf("%s: HTTP %d", url, r.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(r.Body, 8<<20)).Decode(v)
}

// planFirmware works out which official image to put on this router (this laptop needs the internet).
func planFirmware(f map[string]string) (*fwPlan, error) {
	if f["gl"] != "" {
		return nil, errors.New("this is GL.iNet firmware: update it from the router's admin panel (System, Upgrade)")
	}
	if f["board"] == "" || f["target"] == "" {
		return nil, errors.New("the router did not say which board and target it is, so the right firmware cannot be chosen")
	}
	var v openwrtVersions
	if err := getJSON(openwrtDownloads+"/.versions.json", &v); err != nil {
		return nil, fmt.Errorf("this laptop could not reach downloads.openwrt.org (%v). Connect it to the internet and try again", err)
	}
	rel := pickRelease(v, f["release"])
	if rel == "" {
		return nil, errors.New("downloads.openwrt.org did not list a current release")
	}
	base := fmt.Sprintf("%s/releases/%s/targets/%s/", openwrtDownloads, rel, f["target"])
	var p profilesJSON
	if err := getJSON(base+"profiles.json", &p); err != nil {
		return nil, fmt.Errorf("could not read the firmware list for %s: %v", f["target"], err)
	}
	name, sum, title, err := findImage(p, f["board"])
	if err != nil {
		return nil, err
	}
	if _, ok := boards[f["board"]]; ok {
		title = boardName(f)
	}
	return &fwPlan{Current: f["release"], Version: rel, Board: f["board"], Title: title, Image: name, URL: base + name,
		SHA256: sum, Reason: firmwareReason(f)}, nil
}

// download fetches the image and checks it against the SHA-256 that openwrt.org publishes for it.
func download(p *fwPlan, j *job) ([]byte, error) {
	r, err := httpc.Get(p.URL)
	if err != nil {
		return nil, fmt.Errorf("download failed: %v", err)
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return nil, fmt.Errorf("download failed: HTTP %d for %s", r.StatusCode, p.URL)
	}
	if r.ContentLength > 0 {
		j.add(fmt.Sprintf("Downloading OpenWrt %s for the %s (%.1f MB) from downloads.openwrt.org", p.Version, orName(p.Title), float64(r.ContentLength)/1e6))
	}
	b, err := io.ReadAll(io.LimitReader(r.Body, 256<<20))
	if err != nil {
		return nil, fmt.Errorf("download interrupted: %v", err)
	}
	h := sha256.Sum256(b)
	if got := hex.EncodeToString(h[:]); !strings.EqualFold(got, p.SHA256) {
		return nil, fmt.Errorf("the downloaded image does not match openwrt.org's checksum (got %s…, want %s…): not installed", got[:12], p.SHA256[:12])
	}
	j.add("Checked: the image matches the SHA-256 checksum openwrt.org publishes for it")
	return b, nil
}

func orName(s string) string {
	if s == "" {
		return "router"
	}
	return s
}

// firmwareJob updates the connected router to the planned release, keeping its settings, and connects again.
func firmwareJob(p *fwPlan) *job {
	j := &job{}
	curMu.Lock()
	cur = j
	curMu.Unlock()
	go func() {
		rc.mu.Lock()
		c, host := rc.client, rc.host
		rc.mu.Unlock()
		if c == nil {
			j.finish(false, errors.New("not connected to the router"))
			return
		}
		img, err := download(p, j)
		if err != nil {
			j.finish(false, err)
			return
		}
		j.add(fmt.Sprintf("Copying the image to the router (%d KiB)", len(img)/1024))
		if out, err := sshRun(c, "free | awk '/Mem:/ {print $4}'"); err == nil {
			if kb, _ := strconv.Atoi(strings.TrimSpace(out)); kb > 0 && kb*1024 < len(img)+16<<20 {
				j.finish(false, fmt.Errorf("the router has only %d MB of free memory for a %d MB image", kb/1024, len(img)>>20))
				return
			}
		}
		if err := sshUpload(c, img, "/tmp/iq-firmware.bin"); err != nil {
			j.finish(false, err)
			return
		}
		if out, err := sshRun(c, "sysupgrade -T /tmp/iq-firmware.bin 2>&1"); err != nil {
			_, _ = sshRun(c, "rm -f /tmp/iq-firmware.bin")
			j.finish(false, fmt.Errorf("the router refused the image, nothing was changed: %s", lastLine(out)))
			return
		}
		j.add("The router checked the image: it is for this board")
		j.add(fmt.Sprintf("Writing OpenWrt %s and restarting the router (keeps its settings). About 3 minutes: do not unplug it", p.Version))
		_, _ = sshRun(c, "( sleep 2; sysupgrade /tmp/iq-firmware.bin ) >/dev/null 2>&1 </dev/null & echo started")
		c.Close()
		rc.mu.Lock()
		rc.client = nil
		rc.mu.Unlock()
		for t := 0; t < 90 && tcpOpen(host, 22); t++ { // the router goes away while it writes the image
			time.Sleep(2 * time.Second)
		}
		j.add("The router is writing the new firmware and restarting")
		time.Sleep(20 * time.Second)
		if !waitRouterAt(host, 7*time.Minute) {
			j.finish(false, fmt.Errorf("the router has not come back after 7 minutes. Wait a little longer, then run Router Setup again. "+
				"If its lights stay off, the OpenWrt One has a recovery mode: see the kit guide (docs/KIT.md, Router recovery)"))
			return
		}
		time.Sleep(5 * time.Second)
		set := loadSettings()
		nc, pw, err := connectSaved(host, set.RouterUser, set, false)
		if err != nil {
			j.finish(false, fmt.Errorf("the router is back but sign-in failed: %v", err))
			return
		}
		rememberPassword(host, pw)
		f := routerFacts(nc)
		rc.mu.Lock()
		rc.client, rc.facts = nc, f
		rc.mu.Unlock()
		if f["release"] != p.Version {
			j.finish(false, fmt.Errorf("the router came back with OpenWrt %s, not %s: the update did not take", f["release"], p.Version))
			return
		}
		j.add(fmt.Sprintf("✓ The router runs OpenWrt %s now", f["release"]))
		j.mu.Lock()
		j.Result = map[string]any{"firmware_updated": f["release"], "host": host}
		j.mu.Unlock()
		j.finish(true, nil)
	}()
	return j
}
