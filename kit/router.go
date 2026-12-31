//go:build router

// IntentQoS Router Setup: installs IntentQoS on an OpenWrt / GL.iNet router over SSH, configures it for that
// router automatically, and pairs it with the Operator Console. Also updates and uninstalls.
package main

import (
	"archive/tar"
	"bufio"
	"bytes"
	"compress/gzip"
	_ "embed"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"
)

//go:embed embed/router-payload.tar.gz
var routerPayload []byte

const partTitle = "IntentQoS Router Setup"

// ------------------------------------------------------------------ SSH

type routerConn struct {
	mu     sync.Mutex
	client *ssh.Client
	host   string
	facts  map[string]string
}

var rc routerConn

func sshDial(host, user, pass string, trustNew bool) (*ssh.Client, string, error) {
	prof := loadProfile()
	var seenFP string
	cb := func(hostname string, remote net.Addr, key ssh.PublicKey) error {
		fp := fingerprint(key.Marshal())
		seenFP = fp
		known := prof.KnownHosts[host]
		if known != "" && known != fp && !trustNew {
			return fmt.Errorf("HOSTKEY_CHANGED")
		}
		return nil
	}
	answer := func(name, instr string, qs []string, echos []bool) ([]string, error) {
		a := make([]string, len(qs))
		for i := range a {
			a[i] = pass
		}
		return a, nil
	}
	cfg := &ssh.ClientConfig{User: user, HostKeyCallback: cb, Timeout: 10 * time.Second,
		Auth: []ssh.AuthMethod{ssh.Password(pass), ssh.KeyboardInteractive(answer)}}
	addr := host
	if !strings.Contains(addr, ":") {
		addr += ":22"
	}
	c, err := ssh.Dial("tcp", addr, cfg)
	if err != nil {
		if strings.Contains(err.Error(), "HOSTKEY_CHANGED") {
			return nil, seenFP, errors.New("this router's identity (SSH host key) is different from last time. If you reset or " +
				"reflashed the router this is expected: tick 'trust the new router identity' and connect again")
		}
		if strings.Contains(err.Error(), "unable to authenticate") {
			return nil, seenFP, errBadPassword
		}
		return nil, seenFP, fmt.Errorf("could not reach the router's SSH service at %s: %v", addr, err)
	}
	prof.KnownHosts[host] = seenFP
	_ = prof.save()
	return c, seenFP, nil
}

var errBadPassword = errors.New("the router did not accept that password. OpenWrt (Banana Pi OpenWrt One): the root " +
	"password set in LuCI, or router_password in the kit settings file (empty on a new router). GL.iNet: the admin panel password")

// connectSaved signs in without typing: the password this laptop remembers for the router, then the one in the
// kit settings file, then an empty one (a new OpenWrt router). Three tries at most, no loop.
func connectSaved(host, user string, set Settings, trust bool) (*ssh.Client, string, error) {
	var tries []string
	if pw, ok := savedPassword(host); ok {
		tries = append(tries, pw)
	}
	if set.RouterPassword != "" {
		tries = append(tries, set.RouterPassword)
	}
	tries = append(tries, "")
	seen := map[string]bool{}
	for _, pw := range tries {
		if seen[pw] {
			continue
		}
		seen[pw] = true
		c, _, err := sshDial(host, user, pw, trust)
		if err == nil {
			return c, pw, nil
		}
		if !errors.Is(err, errBadPassword) {
			return nil, "", err
		}
	}
	return nil, "", errBadPassword
}

// payloadBuild is the stamp of the files in this kit (router/build_payload.py): two builds of one version differ in it.
func payloadBuild() string {
	z, err := gzip.NewReader(bytes.NewReader(routerPayload))
	if err != nil {
		return ""
	}
	for t := tar.NewReader(z); ; {
		h, err := t.Next()
		if err != nil {
			return ""
		}
		if strings.HasSuffix(h.Name, "/BUILD") {
			b, _ := io.ReadAll(io.LimitReader(t, 64))
			return strings.TrimSpace(string(b))
		}
	}
}

// routerReady: this router already runs this very build of IntentQoS and is paired with this console, so a hands-off
// run (a retake) has nothing to install.
func routerReady(f map[string]string, payload, build, consoleHTTPS string) bool {
	norm := func(u string) string { return strings.TrimRight(strings.TrimSpace(u), "/") }
	// a 4G backup line whose USB tethering drivers did not install (the router had no internet then): install again
	return f["installed"] == payload && f["build"] == build && f["agent"] == "1" && consoleHTTPS != "" && norm(f["controller"]) == norm(consoleHTTPS) &&
		f["usbnet"] != "no"
}

// preflight finds what would stop an install half-way, before anything is uploaded ("" when fine).
func preflight(f map[string]string) string {
	if f["python"] != "" {
		return "" // Python and tc are there already: nothing has to be downloaded
	}
	if f["internet"] == "no" {
		return "the router has no internet connection. Connect its WAN port to your internet (the ISP router or modem) " +
			"and run this again: the first install downloads Python and tc (about 20 MB) from the router's package feed"
	}
	if f["dns"] == "no" && f["internet"] == "yes" {
		return "the router reaches the internet but cannot look up names (DNS), so it cannot download Python and tc. " +
			"Check its DNS settings (LuCI: Network, Interfaces, WAN, Advanced) or restart the internet router, then run this again"
	}
	if kb, err := strconv.Atoi(f["free_kb"]); err == nil && kb > 0 && kb < 22000 {
		return fmt.Sprintf("the router has only %d MB of free space and the install needs about 22 MB. Remove unused "+
			"packages or reset the router to its factory firmware, then run this again", kb/1024)
	}
	return ""
}

func sshRun(c *ssh.Client, cmd string) (string, error) {
	s, err := c.NewSession()
	if err != nil {
		return "", err
	}
	defer s.Close()
	out, err := s.CombinedOutput(cmd)
	return string(out), err
}

func sshStream(c *ssh.Client, cmd string, line func(string)) error {
	s, err := c.NewSession()
	if err != nil {
		return err
	}
	defer s.Close()
	pr, pw := io.Pipe()
	s.Stdout, s.Stderr = pw, pw
	done := make(chan struct{})
	go func() {
		sc := bufio.NewScanner(pr)
		sc.Buffer(make([]byte, 64*1024), 1<<20)
		for sc.Scan() {
			line(sc.Text())
		}
		close(done)
	}()
	err = s.Run(cmd)
	pw.Close()
	<-done
	return err
}

func sshUpload(c *ssh.Client, data []byte, path string) error {
	s, err := c.NewSession()
	if err != nil {
		return err
	}
	defer s.Close()
	s.Stdin = bytes.NewReader(data)
	out, err := s.CombinedOutput("cat > " + shq(path))
	if err != nil {
		return fmt.Errorf("upload failed: %v %s", err, out)
	}
	return nil
}

func shq(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }

// factsScript reads what the router is, from files every OpenWrt has.
const factsScript = `. /etc/openwrt_release 2>/dev/null
echo "release=$DISTRIB_RELEASE"; echo "description=$DISTRIB_DESCRIPTION"
M=$(cat /tmp/sysinfo/model 2>/dev/null); [ -n "$M" ] || M=$(ubus call system board 2>/dev/null | jsonfilter -e '@.model' 2>/dev/null)
[ -n "$M" ] || M=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null); echo "model=$M"
echo "gl=$(cat /etc/glversion 2>/dev/null)"
echo "machine=$(uname -m)"
echo "pm=$(command -v apk >/dev/null 2>&1 && [ -d /etc/apk ] && echo apk || (command -v opkg >/dev/null && echo opkg))"
echo "free_kb=$(df -k /overlay 2>/dev/null | awk 'NR==2 {print $4}')"
echo "mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo)"
echo "installed=$(cat /usr/lib/intentqos/VERSION 2>/dev/null)"
echo "build=$(cat /usr/lib/intentqos/BUILD 2>/dev/null)"
echo "usbnet=$(if [ "$(uci -q get network.iq4g.intentqos)" != 1 ]; then echo none; elif [ -d /sys/module/rndis_host ] || ls /lib/modules/*/rndis_host.ko >/dev/null 2>&1; then echo yes; else echo no; fi)"
echo "lan_ip=$(uci -q get network.lan.ipaddr | cut -d/ -f1)"
echo "python=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if ping -c 1 -W 3 1.1.1.1 >/dev/null 2>&1 || ping -c 1 -W 3 8.8.8.8 >/dev/null 2>&1 || { wget -q -T 8 -O /dev/null http://downloads.openwrt.org/ 2>/dev/null; e=$?; [ $e = 0 ] || [ $e = 8 ]; }; then echo internet=yes; else echo internet=no; fi
if nslookup downloads.openwrt.org >/dev/null 2>&1; then echo dns=yes; else echo dns=no; fi
echo "hwnat=$([ -d /sys/module/mtkhnat ] && echo mtk; [ -d /sys/module/shortcut_fe ] && echo sfe)"
echo "agent=$(uci -q get intentqos.agent.enabled)"
echo "controller=$(uci -q get intentqos.agent.controller_url)"
echo "board=$(cat /tmp/sysinfo/board_name 2>/dev/null)"
echo "target=$DISTRIB_TARGET"
W=$(ubus call network.interface.wan status 2>/dev/null)
echo "wan_ip=$(echo "$W" | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)"
echo "wan_mask=$(echo "$W" | jsonfilter -e '@["ipv4-address"][0].mask' 2>/dev/null)"
L=$(ubus call network.interface.lan status 2>/dev/null)
echo "lan_mask=$(echo "$L" | jsonfilter -e '@["ipv4-address"][0].mask' 2>/dev/null)"
echo "root_pw=$(awk -F: '$1=="root" {print ($2=="" ? "none" : "set")}' /etc/shadow 2>/dev/null)"
WS=none
for r in $(uci -q show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-device$/\1/p'); do WS=off; done
if [ "$WS" = off ]; then
  for s in $(uci -q show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-iface$/\1/p'); do
    [ "$(uci -q get wireless.$s.mode)" = ap ] || continue
    [ "$(uci -q get wireless.$s.disabled)" = 1 ] && continue
    r=$(uci -q get wireless.$s.device); [ "$(uci -q get wireless.$r.disabled)" = 1 ] && continue
    case "$(uci -q get wireless.$s.encryption)" in ""|none|owe) continue ;; esac
    WS="on:$(uci -q get wireless.$s.ssid)"; break
  done
fi
echo "wifi=$WS"`

func routerFacts(c *ssh.Client) map[string]string {
	out, _ := sshRun(c, factsScript)
	f := map[string]string{}
	for _, ln := range strings.Split(out, "\n") {
		if k, v, ok := strings.Cut(strings.TrimSpace(ln), "="); ok {
			f[k] = v
		}
	}
	return f
}

// ------------------------------------------------------------------ install job

type job struct {
	mu       sync.Mutex
	Lines    []string       `json:"lines"`
	Done     bool           `json:"done"`
	OK       bool           `json:"ok"`
	Error    string         `json:"error,omitempty"`
	Result   map[string]any `json:"result,omitempty"`
	Paired   bool           `json:"paired"`
	PairErr  string         `json:"pair_error,omitempty"`
	Enrolled bool           `json:"enrolled"`
	Firmware bool           `json:"firmware_needed"` // the installer said the firmware cannot install kernel modules
}

var cur *job
var curMu sync.Mutex

func (j *job) isDone() bool {
	j.mu.Lock()
	defer j.mu.Unlock()
	return j.Done
}

func (j *job) add(s string) {
	j.mu.Lock()
	j.Lines = append(j.Lines, s)
	j.mu.Unlock()
	logf("%s", s)
}

func (j *job) finish(ok bool, err error) {
	j.mu.Lock()
	j.Done, j.OK = true, ok
	if err != nil {
		j.Error = err.Error()
	}
	j.mu.Unlock()
}

type installReq struct {
	Down    float64 `json:"down"`
	Up      float64 `json:"up"`
	Pair    bool    `json:"pair"`
	PIN     string  `json:"pin"`
	Console string  `json:"console"` // https URL of the console (from discovery) or an address typed by the user
	// the router's Wi-Fi, set up when the router has none yet (a new OpenWrt router ships with its radios off)
	WifiSSID    string `json:"wifi_ssid"`
	WifiKey     string `json:"wifi_key"`
	WifiCountry string `json:"wifi_country"`
}

var resultRe = regexp.MustCompile(`^IQ-RESULT (\{.*\})\s*$`)

func runInstall(c *ssh.Client, req installReq, j *job, extra string) (map[string]any, error) {
	j.add("Uploading IntentQoS to the router (" + itoa(len(routerPayload)/1024) + " KiB)")
	if err := sshUpload(c, routerPayload, "/tmp/intentqos-router.tar.gz"); err != nil {
		return nil, err
	}
	if out, err := sshRun(c, "cd /tmp && rm -rf intentqos-router && tar xzf intentqos-router.tar.gz && rm -f intentqos-router.tar.gz"); err != nil {
		return nil, fmt.Errorf("could not unpack on the router: %v %s", err, out)
	}
	if req.WifiSSID != "" && req.WifiKey != "" {
		extra += " --wifi-ssid " + shq(req.WifiSSID) + " --wifi-key " + shq(req.WifiKey)
		if req.WifiCountry != "" {
			extra += " --wifi-country " + shq(req.WifiCountry)
		}
	}
	cmd := fmt.Sprintf("sh /tmp/intentqos-router/install.sh --down %g --up %g %s", req.Down, req.Up, extra)
	var result map[string]any
	var fail string
	err := sshStream(c, cmd, func(ln string) {
		switch {
		case strings.HasPrefix(ln, "IQ-STEP "):
			j.add(strings.TrimPrefix(ln, "IQ-STEP "))
		case strings.HasPrefix(ln, "IQ-WARN "):
			j.add("⚠ " + strings.TrimPrefix(ln, "IQ-WARN "))
		case strings.HasPrefix(ln, "IQ-FIRMWARE"):
			j.mu.Lock()
			j.Firmware = true
			j.mu.Unlock()
		case strings.HasPrefix(ln, "IQ-FAIL "):
			fail = strings.TrimPrefix(ln, "IQ-FAIL ")
			j.add("✗ " + fail)
		default:
			if m := resultRe.FindStringSubmatch(ln); m != nil {
				_ = json.Unmarshal([]byte(m[1]), &result)
			}
		}
	})
	if fail != "" {
		return nil, errors.New(fail)
	}
	if err != nil {
		return nil, fmt.Errorf("installer stopped: %v", err)
	}
	if result == nil {
		return nil, errors.New("the installer finished without a result (see /tmp/intentqos-install.log on the router)")
	}
	return result, nil
}

func pairRouter(c *ssh.Client, req installReq, res map[string]any, j *job) error {
	ci, err := resolveConsole(req.Console)
	if err != nil {
		return err
	}
	lanDev, _ := res["lan"].(string)
	mac, _ := sshRun(c, "cat /sys/class/net/"+shq(lanDev)+"/address 2>/dev/null || cat /sys/class/net/eth0/address")
	serial := "IQ-" + strings.ToUpper(strings.ReplaceAll(strings.TrimSpace(mac), ":", ""))
	if len(serial) < 8 {
		serial = "IQ-" + strings.ReplaceAll(fmt.Sprint(res["lan_ip"]), ".", "")
	}
	model := strings.TrimSpace(rc.facts["model"])
	if model == "" {
		model = "OpenWrt router"
	}
	body := map[string]any{"role": "router", "serial": serial, "name": model,
		"hw_model": model, "lan_ip": res["lan_ip"], "router_key": res["key"], "down_mbit": req.Down, "up_mbit": req.Up,
		"firmware": res["firmware"], "version": res["version"]}
	var b struct {
		ControllerURL string `json:"controller_url"`
		CA            string `json:"ca_pem"`
		Pub           string `json:"release_pubkey"`
		Claim         string `json:"claim_code"`
		Serial        string `json:"serial"`
	}
	j.add("Pairing with the Operator Console at " + ci.IP)
	if err := pairWithConsole(ci.HTTPS, req.PIN, body, &b); err != nil {
		return fmt.Errorf("pairing failed: %v", err)
	}
	// outside the payload folder: runInstall unpacks the payload again, which replaces that folder
	if err := sshUpload(c, []byte(b.CA), "/tmp/intentqos-operator-ca.pem"); err != nil {
		return err
	}
	extra := fmt.Sprintf("--no-deps --controller %s --claim %s --pubkey %s --ca /tmp/intentqos-operator-ca.pem --serial %s",
		shq(b.ControllerURL), shq(b.Claim), shq(b.Pub), shq(b.Serial))
	if _, err := runInstall(c, req, j, extra); err != nil {
		return err
	}
	prof := loadProfile()
	prof.Console, prof.ConsoleCA = ci, b.CA
	prof.upsertRouter(RouterInfo{Serial: b.Serial, Name: model, LanIP: fmt.Sprint(res["lan_ip"]), Key: fmt.Sprint(res["key"]),
		Console: fmt.Sprint(res["console"]), Firmware: fmt.Sprint(res["firmware"]), Version: fmt.Sprint(res["version"])})
	_ = prof.save()
	j.add("Paired: the router now connects to the Operator Console by itself")
	return nil
}

var discover, lookAt, lookAgain = discoverConsoles, consoleAt, 3 * time.Second

// resolveConsole finds the console that was found earlier (its https address), or any one ("").
func resolveConsole(s string) (*ConsoleInfo, error) {
	s = strings.TrimSpace(s)
	if s != "" && !strings.HasPrefix(s, "https://") {
		return lookAt(s) // typed by a person
	}
	err := errors.New("no Operator Console found on this network: start IntentQoS Operator Console, or type its address")
	for i := 0; i < 4; i++ {
		if i > 0 {
			time.Sleep(lookAgain)
		}
		found := discover(1500 * time.Millisecond)
		for _, c := range found {
			if s == "" || strings.TrimRight(c.HTTPS, "/") == strings.TrimRight(s, "/") {
				return &c, nil
			}
		}
		if s != "" {
			var c *ConsoleInfo
			if c, err = lookAt(s); err == nil {
				return c, nil
			}
		}
		// its laptop has another address since the home network moved. Whether it is the right console is proved by the PIN
		if len(found) > 0 {
			return &found[0], nil
		}
	}
	return nil, err
}

// outcome is what IntentQoS Start is told: a router without its console is not ready.
func outcome(pairErr string) (state, msg string) {
	if pairErr != "" {
		return "failed", "IntentQoS runs on the router, but the router is not paired with the Operator Console (" + pairErr + ")"
	}
	return "ready", "IntentQoS is installed on the router"
}

func waitEnrolled(c *ssh.Client, j *job, limit time.Duration) bool {
	deadline := time.Now().Add(limit)
	for time.Now().Before(deadline) {
		out, _ := sshRun(c, "intentqos-ctl status")
		var st struct {
			Enrolled int `json:"enrolled"`
		}
		if json.Unmarshal([]byte(strings.TrimSpace(out)), &st) == nil && st.Enrolled == 1 {
			return true
		}
		time.Sleep(2 * time.Second)
	}
	return false
}

// firstTime does what a new router needs before IntentQoS goes on: an admin password (a new OpenWrt router has
// none) and a home network that does not clash with the ISP router's. Returns the connection to use next.
func firstTime(c *ssh.Client, j *job) (*ssh.Client, error) {
	rc.mu.Lock()
	f, host := rc.facts, rc.host
	rc.mu.Unlock()
	set := loadSettings()
	if f["root_pw"] == "none" {
		if set.RouterPassword != "" {
			if err := setRootPassword(c, set.RouterPassword); err != nil {
				j.add("⚠ Could not set the router's admin password: " + err.Error())
			} else {
				rememberPassword(host, set.RouterPassword)
				f["root_pw"] = "set"
				j.add("Set the router's admin password (router_password in the kit settings file; LuCI and SSH use it)")
			}
		} else {
			j.add("⚠ This router has no admin password yet: set one in LuCI (System, Administration), or put router_password in the kit settings file")
		}
	}
	to := lanConflict(f)
	if to == "" {
		return c, nil
	}
	newIP, _, _ := strings.Cut(to, "/")
	j.add(fmt.Sprintf("The router's home network (%s) is the same as the internet router's on its WAN side (%s), so it cannot reach "+
		"the internet. Moving the home network to %s: this laptop's connection drops for a few seconds", f["lan_ip"]+"/"+f["lan_mask"], f["wan_ip"], to))
	if err := moveLAN(c, to); err != nil {
		return nil, err
	}
	c.Close()
	time.Sleep(6 * time.Second)
	renewAddress()
	if !waitRouterAt(newIP, 2*time.Minute) {
		return nil, fmt.Errorf("moved the router's home network to %s, but this laptop has not reached it yet. Unplug and plug in the "+
			"cable (or reconnect the Wi-Fi), then run Router Setup again: it finds the router at %s", to, newIP)
	}
	nc, pw, err := connectSaved(newIP, set.RouterUser, set, true)
	if err != nil {
		return nil, fmt.Errorf("the router moved to %s, but signing in again failed: %v", newIP, err)
	}
	rememberPassword(newIP, pw)
	nf := routerFacts(nc)
	rc.mu.Lock()
	rc.client, rc.host, rc.facts = nc, newIP, nf
	rc.mu.Unlock()
	j.add(fmt.Sprintf("✓ The router's home network is %s now (router at %s), and its internet works: %s", to, newIP, nf["internet"]))
	return nc, nil
}

func installJob(req installReq) *job {
	j := &job{}
	curMu.Lock()
	cur = j
	curMu.Unlock()
	go func() {
		rc.mu.Lock()
		c := rc.client
		rc.mu.Unlock()
		if c == nil {
			j.finish(false, errors.New("not connected to the router"))
			return
		}
		c, err := firstTime(c, j)
		if err != nil {
			announce("router-setup", "failed", err.Error(), "")
			j.finish(false, err)
			return
		}
		res, err := runInstall(c, req, j, "")
		if err != nil {
			announce("router-setup", "failed", err.Error(), "")
			j.finish(false, err)
			return
		}
		if fmt.Sprint(res["wifi_set"]) == "1" {
			res["wifi_password"] = req.WifiKey
		} else if w := rc.facts["wifi"]; fmt.Sprint(res["wifi"]) == "" && strings.HasPrefix(w, "on:") {
			res["wifi"] = strings.TrimPrefix(w, "on:") // already set up: say which network, unchanged
		}
		res["board_name"] = boardName(rc.facts)
		res["admin_password"] = rc.facts["root_pw"]
		j.mu.Lock()
		j.Result = res
		j.mu.Unlock()
		prof := loadProfile()
		prof.upsertRouter(RouterInfo{Serial: "router-" + fmt.Sprint(res["lan_ip"]), Name: rc.facts["model"], LanIP: fmt.Sprint(res["lan_ip"]),
			Key: fmt.Sprint(res["key"]), Console: fmt.Sprint(res["console"]), Firmware: fmt.Sprint(res["firmware"]), Version: fmt.Sprint(res["version"])})
		_ = prof.save()
		if req.Pair {
			if err := pairRouter(c, req, res, j); err != nil {
				j.add("✗ " + err.Error())
				j.mu.Lock()
				j.PairErr = err.Error()
				j.mu.Unlock()
			} else {
				j.mu.Lock()
				j.Paired = true
				j.mu.Unlock()
				j.add("Waiting for the router to enrol with the console")
				ok := waitEnrolled(c, j, 60*time.Second)
				j.mu.Lock()
				j.Enrolled = ok
				j.mu.Unlock()
				if ok {
					j.add("Router enrolled and reporting to the Operator Console")
				} else {
					j.add("⚠ The router has not enrolled yet. It keeps trying; check that the console laptop is on the same network")
				}
			}
		}
		_, _ = sshRun(c, "rm -rf /tmp/intentqos-router /tmp/intentqos-operator-ca.pem")
		state, msg := outcome(j.PairErr)
		announce("router-setup", state, msg, fmt.Sprint(res["lan_ip"]))
		j.finish(true, nil)
	}()
	return j
}

// ------------------------------------------------------------------ finding the router

type candidate struct {
	IP    string `json:"ip"`
	SSH   bool   `json:"ssh"`
	Web   bool   `json:"web"`
	Label string `json:"label"`
}

func findRouters() []candidate {
	ips := defaultGateways()
	labels := map[string]string{}
	for _, g := range ips {
		labels[g] = "this laptop's router (default gateway)"
	}
	for _, x := range []string{"192.168.1.1", "192.168.50.1", "192.168.8.1"} {
		if _, ok := labels[x]; !ok {
			labels[x] = map[string]string{"192.168.8.1": "GL.iNet default address", "192.168.1.1": "OpenWrt default address (Banana Pi OpenWrt One)",
				"192.168.50.1": "IntentQoS home network (after Router Setup moved it)"}[x]
			ips = append(ips, x)
		}
	}
	var mu sync.Mutex
	var wg sync.WaitGroup
	var out []candidate
	for _, ip := range uniq(ips) {
		wg.Add(1)
		go func(ip string) {
			defer wg.Done()
			c := candidate{IP: ip, Label: labels[ip], SSH: tcpOpen(ip, 22), Web: tcpOpen(ip, 80)}
			if c.SSH || c.Web {
				mu.Lock()
				out = append(out, c)
				mu.Unlock()
			}
		}(ip)
	}
	wg.Wait()
	order := map[string]int{}
	for i, ip := range ips {
		order[ip] = i
	}
	sort.Slice(out, func(a, b int) bool {
		if out[a].SSH != out[b].SSH {
			return out[a].SSH
		}
		return order[out[a].IP] < order[out[b].IP]
	})
	return out
}

func tcpOpen(ip string, port int) bool {
	c, err := net.DialTimeout("tcp", net.JoinHostPort(ip, itoa(port)), 1200*time.Millisecond)
	if err != nil {
		return false
	}
	c.Close()
	return true
}

// ------------------------------------------------------------------ program

func runPart(args []string) {
	fs := flag.NewFlagSet("router-setup", flag.ExitOnError)
	host := fs.String("host", "", "command-line mode: router address (e.g. 192.168.8.1)")
	user := fs.String("user", "root", "SSH user")
	pass := fs.String("password", "", "router password (or set INTENTQOS_ROUTER_PASSWORD)")
	down := fs.Float64("down", 100, "plan download speed, Mbit/s")
	up := fs.Float64("up", 100, "plan upload speed, Mbit/s")
	pin := fs.String("pin", "", "pair with the Operator Console using this PIN")
	console := fs.String("console", "", "Operator Console address (default: find it on the network)")
	uninstall := fs.Bool("uninstall", false, "remove IntentQoS from the router")
	purge := fs.Bool("purge", false, "with --uninstall: also delete settings and the router key")
	trust := fs.Bool("trust-new-hostkey", false, "accept a changed router SSH key (after a reset)")
	wssid := fs.String("wifi-ssid", "", "turn the router's Wi-Fi on with this name if it has none (default: wifi_name in the kit settings)")
	wkey := fs.String("wifi-key", "", "Wi-Fi password, 8 to 63 characters (default: wifi_password in the kit settings)")
	_ = fs.Parse(args)
	setupLog("router-setup")
	if *pass == "" {
		*pass = os.Getenv("INTENTQOS_ROUTER_PASSWORD")
	}
	if *host != "" {
		set := loadSettings()
		if *wssid == "" {
			*wssid, *wkey = set.WifiName, set.WifiPassword
		}
		cliWifi = installReq{WifiSSID: *wssid, WifiKey: *wkey, WifiCountry: set.WifiCountry}
		os.Exit(cliRouter(*host, *user, *pass, *down, *up, *pin, *console, *uninstall, *purge, *trust))
	}
	app := newApp()
	app.Mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write(webFile("router.html"))
	})
	app.Mux.HandleFunc("/api/find", func(w http.ResponseWriter, r *http.Request) {
		var cons []ConsoleInfo
		var routers []candidate
		var wg sync.WaitGroup
		wg.Add(2)
		go func() { defer wg.Done(); cons = discoverConsoles(1500 * time.Millisecond) }()
		go func() { defer wg.Done(); routers = findRouters() }()
		wg.Wait()
		writeJSON(w, 200, map[string]any{"routers": routers, "consoles": cons, "version": version})
	})
	app.Mux.HandleFunc("/api/settings", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, loadSettings().settingsJSON())
	})
	app.Mux.HandleFunc("/api/connect", func(w http.ResponseWriter, r *http.Request) {
		var q struct {
			Host, User, Password, Console string
			Trust, UseSaved               bool
		}
		if err := readJSON(r, &q); err != nil {
			errJSON(w, err)
			return
		}
		if q.User == "" {
			q.User = "root"
		}
		// a second window (a refresh, a second double-click) while an install runs: do not swap the SSH connection
		// out from under it; that window follows the running install instead
		curMu.Lock()
		running := cur != nil && !cur.isDone()
		curMu.Unlock()
		if running {
			writeJSON(w, 200, map[string]any{"busy": true})
			return
		}
		var c *ssh.Client
		var err error
		pw := q.Password
		if q.UseSaved && pw == "" {
			c, pw, err = connectSaved(q.Host, q.User, loadSettings(), q.Trust)
		} else {
			c, _, err = sshDial(q.Host, q.User, q.Password, q.Trust)
		}
		if err != nil {
			if errors.Is(err, errBadPassword) {
				writeJSON(w, 401, map[string]any{"error": err.Error(), "need_password": true})
				return
			}
			errJSON(w, err)
			return
		}
		rememberPassword(q.Host, pw)
		f := routerFacts(c)
		rc.mu.Lock()
		if rc.client != nil {
			rc.client.Close()
		}
		rc.client, rc.host, rc.facts = c, q.Host, f
		rc.mu.Unlock()
		if f["release"] == "" {
			errJSON(w, errors.New("this device is not running OpenWrt, prplOS or GL.iNet firmware"))
			return
		}
		build := payloadBuild()
		ready := routerReady(f, version, build, q.Console)
		if ready {
			announce("router-setup", "ready", "IntentQoS is installed and paired", q.Host)
		}
		res := map[string]any{"facts": f, "payload_version": version, "same": f["installed"] == version && f["build"] == build, "ready": ready,
			"preflight": preflight(f), "board_name": boardName(f), "firmware_reason": firmwareReason(f), "lan_conflict": lanConflict(f)}
		if b, ok := boards[f["board"]]; ok {
			res["board_note"] = b.Note
		}
		for _, ri := range loadProfile().Routers {
			if ri.LanIP == q.Host || ri.LanIP == f["lan_ip"] {
				res["router"] = ri
			}
		}
		writeJSON(w, 200, res)
	})
	app.Mux.HandleFunc("/api/install", func(w http.ResponseWriter, r *http.Request) {
		var q installReq
		if err := readJSON(r, &q); err != nil {
			errJSON(w, err)
			return
		}
		if q.Down <= 0 || q.Up <= 0 || q.Down > 10000 || q.Up > 10000 {
			errJSON(w, errors.New("enter your plan's download and upload speeds in Mbit/s"))
			return
		}
		installJob(q)
		writeJSON(w, 200, map[string]any{"ok": true})
	})
	app.Mux.HandleFunc("/api/pair", func(w http.ResponseWriter, r *http.Request) {
		var q installReq
		if err := readJSON(r, &q); err != nil {
			errJSON(w, err)
			return
		}
		curMu.Lock()
		prev := cur
		curMu.Unlock()
		if prev == nil || prev.Result == nil {
			errJSON(w, errors.New("install first"))
			return
		}
		j := &job{Result: prev.Result}
		curMu.Lock()
		cur = j
		curMu.Unlock()
		go func() {
			rc.mu.Lock()
			c := rc.client
			rc.mu.Unlock()
			if err := pairRouter(c, q, j.Result, j); err != nil {
				j.mu.Lock()
				j.PairErr = err.Error()
				j.mu.Unlock()
				j.add("✗ " + err.Error())
				j.finish(true, nil)
				return
			}
			_, msg := outcome("")
			announce("router-setup", "ready", msg, fmt.Sprint(j.Result["lan_ip"]))
			j.mu.Lock()
			j.Paired = true
			j.mu.Unlock()
			ok := waitEnrolled(c, j, 60*time.Second)
			j.mu.Lock()
			j.Enrolled = ok
			j.mu.Unlock()
			_, _ = sshRun(c, "rm -rf /tmp/intentqos-router /tmp/intentqos-operator-ca.pem")
			j.finish(true, nil)
		}()
		writeJSON(w, 200, map[string]any{"ok": true})
	})
	app.Mux.HandleFunc("/api/uninstall", func(w http.ResponseWriter, r *http.Request) {
		var q struct{ Purge bool }
		_ = readJSON(r, &q)
		rc.mu.Lock()
		c := rc.client
		rc.mu.Unlock()
		if c == nil {
			errJSON(w, errors.New("not connected"))
			return
		}
		cmd := "sh /usr/lib/intentqos/uninstall.sh"
		if q.Purge {
			cmd += " --purge"
		}
		out, err := sshRun(c, cmd)
		if err != nil && !strings.Contains(out, `"removed":true`) {
			errJSON(w, fmt.Errorf("uninstall failed: %v %s", err, lastLine(out)))
			return
		}
		var steps []string
		for _, ln := range strings.Split(out, "\n") {
			if strings.HasPrefix(ln, "IQ-STEP ") {
				steps = append(steps, strings.TrimPrefix(ln, "IQ-STEP "))
			}
		}
		writeJSON(w, 200, map[string]any{"ok": true, "steps": steps})
	})
	app.Mux.HandleFunc("/api/firmware/plan", func(w http.ResponseWriter, r *http.Request) {
		rc.mu.Lock()
		f := rc.facts
		rc.mu.Unlock()
		if f == nil {
			errJSON(w, errors.New("not connected"))
			return
		}
		p, err := planFirmware(f)
		if err != nil {
			errJSON(w, err)
			return
		}
		writeJSON(w, 200, p)
	})
	app.Mux.HandleFunc("/api/firmware", func(w http.ResponseWriter, r *http.Request) {
		rc.mu.Lock()
		f := rc.facts
		rc.mu.Unlock()
		if f == nil {
			errJSON(w, errors.New("not connected"))
			return
		}
		p, err := planFirmware(f)
		if err != nil {
			errJSON(w, err)
			return
		}
		if p.Version == f["release"] {
			errJSON(w, fmt.Errorf("the router already runs OpenWrt %s, the newest release of its series", p.Version))
			return
		}
		firmwareJob(p)
		writeJSON(w, 200, map[string]any{"ok": true, "plan": p})
	})
	app.Mux.HandleFunc("/api/job", func(w http.ResponseWriter, r *http.Request) {
		curMu.Lock()
		j := cur
		curMu.Unlock()
		if j == nil {
			writeJSON(w, 200, map[string]any{"idle": true})
			return
		}
		j.mu.Lock()
		defer j.mu.Unlock()
		writeJSON(w, 200, j)
	})
	url, err := app.Serve()
	if err != nil {
		msgBox(partTitle, err.Error())
		return
	}
	openWindow(url, "router-setup", 900, 820)
	app.WaitClosed(20 * time.Second)
}

func lastLine(s string) string {
	ls := strings.Split(strings.TrimSpace(s), "\n")
	return ls[len(ls)-1]
}

// cliRouter is the scripted form of the same steps (also used by the kit's end-to-end test).
var cliWifi installReq

func cliRouter(host, user, pass string, down, up float64, pin, console string, uninstall, purge, trust bool) int {
	c, _, err := sshDial(host, user, pass, trust)
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		return 2
	}
	defer c.Close()
	rc.client, rc.host, rc.facts = c, host, routerFacts(c)
	fmt.Printf("router: %s %s (%s), packages: %s, internet: %s, IntentQoS installed: %s\n", rc.facts["model"], rc.facts["description"],
		rc.facts["machine"], rc.facts["pm"], rc.facts["internet"], orNone(rc.facts["installed"]))
	if uninstall {
		cmd := "sh /usr/lib/intentqos/uninstall.sh"
		if purge {
			cmd += " --purge"
		}
		out, err := sshRun(c, cmd)
		fmt.Print(out)
		if err != nil {
			return 1
		}
		return 0
	}
	j := installJob(installReq{Down: down, Up: up, Pair: pin != "", PIN: pin, Console: console,
		WifiSSID: cliWifi.WifiSSID, WifiKey: cliWifi.WifiKey, WifiCountry: cliWifi.WifiCountry})
	printed := 0
	for {
		time.Sleep(300 * time.Millisecond)
		j.mu.Lock()
		for ; printed < len(j.Lines); printed++ {
			fmt.Println("  " + j.Lines[printed])
		}
		done, ok, e, res, perr := j.Done, j.OK, j.Error, j.Result, j.PairErr
		j.mu.Unlock()
		if done {
			if !ok {
				fmt.Fprintln(os.Stderr, "error:", e)
				return 1
			}
			b, _ := json.MarshalIndent(res, "", "  ")
			fmt.Println(string(b))
			if perr != "" {
				return 3
			}
			return 0
		}
	}
}

func orNone(s string) string {
	if s == "" {
		return "no"
	}
	return s
}
