// Windows firewall rules for the Operator Console: the home network may reach it, nothing else may.
package main

import (
	"fmt"
	"os/exec"
	"strings"
)

// The number changes whenever the rules change, so that a laptop with older rules gets the new ones (once, with
// Windows' permission question). No spaces: netsh parses name=... itself.
const fwRule = "IntentQoS-Operator-Console-2"

var fwOld = []string{"IntentQoS-Operator-Console"} // names used by earlier versions, removed when the new rules go in

var fwParts = []string{"", "-Discovery", "-Lab", "-LabUDP", "-App1", "-App2", "-App3"}

func netsh(args ...string) (string, error) {
	cmd := exec.Command("netsh", append([]string{"advfirewall", "firewall"}, args...)...)
	hideWindow(cmd)
	out, err := cmd.CombinedOutput()
	return string(out), err
}

func firewallRulesPresent(python string) bool {
	for _, n := range []string{"", "-LabUDP", "-App1", "-App2"} {
		if _, err := netsh("show", "rule", "name="+fwRule+n); err != nil {
			return false
		}
	}
	// the Python runtime moves when the console is updated: its rule must name the current one
	out, _ := netsh("show", "rule", "name="+fwRule+"-App2", "verbose")
	return strings.Contains(strings.ToLower(out), strings.ToLower(python))
}

// firewallRules: one rule per port and one per program, each for this laptop's own network only. Home networks are
// often marked "public" by Windows, so the rules hold on every profile; "localsubnet" is what keeps others out.
func firewallRules(httpsPort, appPort int, programs []string) [][]string {
	port := func(name, proto, ports string) []string {
		return []string{"name=" + fwRule + name, "dir=in", "action=allow", "protocol=" + proto, "localport=" + ports,
			"remoteip=localsubnet", "profile=any"}
	}
	rules := [][]string{
		port("", "TCP", fmt.Sprintf("%d,%d", httpsPort, appPort)),
		port("-Discovery", "UDP", itoa(discoveryPort)),
		port("-Lab", "TCP", itoa(labHTTPSPort)),
		port("-LabUDP", "UDP", itoa(labUDPPort)),
	}
	for i, p := range programs {
		rules = append(rules, []string{fmt.Sprintf("name=%s-App%d", fwRule, i+1), "dir=in", "action=allow", "program=" + p,
			"enable=yes", "remoteip=localsubnet", "profile=any"})
	}
	return rules
}

func addFirewallRules(httpsPort, appPort int, programs []string) error {
	for _, base := range append([]string{fwRule}, fwOld...) { // re-adding: no duplicates, and no older, wider rules left
		for _, n := range fwParts {
			_, _ = netsh("delete", "rule", "name="+base+n)
		}
	}
	for _, p := range programs {
		// a Cancel on Windows' own prompt leaves a "block" rule for the program, and block wins over allow
		_, _ = netsh("delete", "rule", "name=all", "dir=in", "program="+p)
	}
	for _, r := range firewallRules(httpsPort, appPort, programs) {
		if out, err := netsh(append([]string{"add", "rule"}, r...)...); err != nil {
			return fmt.Errorf("netsh: %v %s", err, out)
		}
	}
	return nil
}
