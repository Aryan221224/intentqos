package main

import (
	"encoding/binary"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"unicode/utf16"
)

func TestParseSettingsBasic(t *testing.T) {
	s := parseSettings([]byte("team_pin = 482 913\nplan_down=100 # Mbit/s\nplan_up = 40\nauto = yes\ntests = call, game\ntest_seconds = 30\nfailover = no\n"))
	if s.TeamPIN != "482913" || s.PlanDown != 100 || s.PlanUp != 40 || !s.Auto || s.Failover || s.TestSeconds != 30 {
		t.Fatalf("%+v", s)
	}
	if len(s.Tests) != 2 || s.Tests[0] != "call" || s.Tests[1] != "game" || s.RouterUser != "root" {
		t.Fatalf("%+v", s)
	}
	if len(s.Warnings) != 0 {
		t.Fatalf("unexpected warnings %v", s.Warnings)
	}
}

func TestParseSettingsBOMAndUTF16(t *testing.T) {
	if s := parseSettings([]byte("\xEF\xBB\xBFteam_pin=123456\r\n")); s.TeamPIN != "123456" {
		t.Fatalf("utf-8 BOM: %+v", s)
	}
	u := utf16.Encode([]rune("team_pin = 654321\r\nauto = on\r\n"))
	b := []byte{0xFF, 0xFE}
	for _, c := range u {
		b = binary.LittleEndian.AppendUint16(b, c)
	}
	if s := parseSettings(b); s.TeamPIN != "654321" || !s.Auto {
		t.Fatalf("utf-16le: %+v", s)
	}
	be := []byte{0xFE, 0xFF}
	for _, c := range u {
		be = binary.BigEndian.AppendUint16(be, c)
	}
	if s := parseSettings(be); s.TeamPIN != "654321" {
		t.Fatalf("utf-16be: %+v", s)
	}
}

func TestParseSettingsBadPIN(t *testing.T) {
	s := parseSettings([]byte("team_pin = 12345\nplan_down = fast\n"))
	if s.TeamPIN != "" || s.PlanDown != 0 {
		t.Fatalf("%+v", s)
	}
	if len(s.Warnings) != 2 || !strings.Contains(s.Warnings[0], "6 digits") {
		t.Fatalf("warnings %v", s.Warnings)
	}
}

func TestSettingsJSONHidesPassword(t *testing.T) {
	j := parseSettings([]byte("router_password = secret\n")).settingsJSON()
	if _, ok := j["router_password"]; ok || j["has_password"] != true {
		t.Fatalf("%v", j)
	}
	for _, v := range j {
		if s, ok := v.(string); ok && s == "secret" {
			t.Fatal("password leaked")
		}
	}
}

func TestLoadSettingsMissingFile(t *testing.T) {
	t.Setenv("INTENTQOS_SETTINGS", filepath.Join(t.TempDir(), "none.txt"))
	if s := loadSettings(); s.Found || s.RouterUser != "root" || s.Auto {
		t.Fatalf("%+v", s)
	}
}

func TestBusyPorts(t *testing.T) {
	ln, err := net.Listen("tcp", ":0")
	if err != nil {
		t.Skip(err)
	}
	defer ln.Close()
	p := ln.Addr().(*net.TCPAddr).Port
	if got := busyPorts([]int{p}, nil); len(got) != 1 || got[0] != p {
		t.Fatalf("busyPorts = %v, want [%d]", got, p)
	}
	ln.Close()
	if got := busyPorts([]int{p}, nil); len(got) != 0 {
		t.Fatalf("free port reported busy: %v", got)
	}
}

func TestUnblockSiblingsNoPanic(t *testing.T) {
	d := t.TempDir()
	_ = os.WriteFile(filepath.Join(d, "IntentQoS Test Kit.exe"), []byte("x"), 0o644)
	unblockIn(d)
}

func TestParseSettingsWifi(t *testing.T) {
	s := parseSettings([]byte("wifi_name = IntentQoS Home\nwifi_password = gold-mango-42\nwifi_country = in\n"))
	if s.WifiName != "IntentQoS Home" || s.WifiPassword != "gold-mango-42" || s.WifiCountry != "IN" || len(s.Warnings) != 0 {
		t.Fatalf("got %+v", s)
	}
	if d := parseSettings(nil); d.WifiCountry != "IN" {
		t.Errorf("default country: %q", d.WifiCountry)
	}
	bad := parseSettings([]byte("wifi_password = short\nwifi_name = a'b\nwifi_country = IND\nrouter_password = ok\n"))
	if bad.WifiPassword != "" || bad.WifiName != "" || bad.WifiCountry != "IN" || len(bad.Warnings) != 3 {
		t.Errorf("bad values must be ignored with a warning each: %+v", bad)
	}
	if j := (Settings{WifiName: "x"}).settingsJSON(); j["wifi_name"] != "" {
		t.Error("a Wi-Fi name without a password must not be offered")
	}
}

// The settings file that ships in every kit must parse cleanly once kit/build.py has filled it in.
func TestShippedSettingsTemplate(t *testing.T) {
	b, err := os.ReadFile("dist-files/IntentQoS Kit Settings.txt")
	if err != nil {
		t.Fatal(err)
	}
	s := strings.NewReplacer("@PIN@", "123456", "@ROUTER_PASSWORD@", "abcd-efgh-jkmn", "@WIFI_PASSWORD@", "pqrs-tuvw-xyz2").Replace(string(b))
	if strings.Contains(s, "@") && strings.Contains(strings.SplitN(s, "#", 2)[0], "@") {
		t.Fatal("a placeholder was left in the template")
	}
	got := parseSettings([]byte(s))
	if len(got.Warnings) != 0 {
		t.Fatalf("warnings: %v", got.Warnings)
	}
	if got.TeamPIN != "123456" || got.RouterPassword != "abcd-efgh-jkmn" || got.WifiName != "IntentQoS" ||
		got.WifiPassword != "pqrs-tuvw-xyz2" || got.WifiCountry != "IN" || !got.Auto {
		t.Errorf("got %+v", got)
	}
}
