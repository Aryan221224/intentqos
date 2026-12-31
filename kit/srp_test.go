package main

import (
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"os"
	"strings"
	"testing"
	"time"
)

func hx(t *testing.T, s string) *big.Int {
	t.Helper()
	n, ok := new(big.Int).SetString(strings.ReplaceAll(s, " ", ""), 16)
	if !ok {
		t.Fatalf("bad hex %q", s)
	}
	return n
}

// RFC 5054, Appendix B (SHA-1, 1024-bit group).
func TestSrpRFC5054Vector(t *testing.T) {
	G := newSrpGroup("EEAF0AB9ADB38DD69C33F80AFA8FC5E86072618775FF3C0B9EA2314C9C256576D674DF7496EA81D3383B4813D692C6E0"+
		"E0D5D8E250B98BE48E495C1D6089DAD15DC7D7B46154D6B6CE8EF4AD69B15D4982559B297BCF1885C529F566660E57EC"+
		"68EDBC3C05726CC02FD4CBF4976EAA9AFD5138FE8376435B9FC61D2FC0EB06E3", 2, sha1.New)
	salt, _ := hex.DecodeString("BEB25379D1A8581EB5A727673A2441EE")
	x := G.x(salt, "alice", "password123")
	if x.Cmp(hx(t, "94B7555AABE9127CC58CCF4993DB6CF84D16C124")) != 0 {
		t.Fatalf("x = %x", x)
	}
	a := hx(t, "60975527035CF2AD1989806F0407210BC81EDC04E2762A56AFD529DDDA2D4393")
	A := new(big.Int).Exp(G.g, a, G.N)
	B := hx(t, "BD0C61512C692C0CB6D041FA01BB152D4916A1E77AF46AE105393011BAF38964DC46A0670DD125B95A981652236F99D9B681CBF8"+
		"7837EC996C6DA04453728610D0C6DDB58B318885D7D82C7F8DEB75CE7BD4FBAA37089E6F9C6059F388838E7A00030B331EB76840"+
		"910440B1B27AAEAEEB4012B7D7665238A8E3FB004B117B58")
	u := G.u(A, B)
	if u.Cmp(hx(t, "CE38B9593487DA98554ED47D70A7AE5F462EF019")) != 0 {
		t.Fatalf("u = %x", u)
	}
	S := G.clientSecret(B, a, x, u)
	if !strings.HasPrefix(strings.ToUpper(S.Text(16)), "B0DC82BABCF30674AE450C0287745E7990A3381F63B387AAF271A10D") {
		t.Fatalf("S = %x", S)
	}
}

func loadVector(t *testing.T) (map[string]string, []byte) {
	t.Helper()
	b, err := os.ReadFile("testdata/pairing_vector.json")
	if err != nil {
		t.Fatal(err)
	}
	m := map[string]string{}
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatal(err)
	}
	fp, _ := hex.DecodeString(m["cert_fp"])
	return m, fp
}

// The console is Python and this program is Go: both must compute the same proofs (testdata made by intentqos/srp.py).
func TestSrpMatchesTheConsole(t *testing.T) {
	v, fp := loadVector(t)
	c := &srpClient{G: pairingGroup, pin: v["pin"], a: hx(t, v["a"])}
	c.A = new(big.Int).Exp(c.G.g, c.a, c.G.N)
	if c.A.Text(16) != v["A"] {
		t.Fatal("A differs")
	}
	salt, _ := hex.DecodeString(v["salt"])
	if err := c.answer(salt, hx(t, v["B"])); err != nil {
		t.Fatal(err)
	}
	if hex.EncodeToString(c.K) != v["K"] {
		t.Fatal("K differs")
	}
	if hex.EncodeToString(c.proof(fp)) != v["m1"] {
		t.Fatal("m1 differs")
	}
	m2, _ := hex.DecodeString(v["m2"])
	if !c.check(m2) {
		t.Fatal("the console's proof is not accepted")
	}
	if c.mac("pair", []byte(`{"role":"testkit"}`)) != v["mac_pair"] {
		t.Fatal("message mac differs")
	}
}

func TestSrpRefusesBadPublicValues(t *testing.T) {
	c, err := newSrpClient("123456")
	if err != nil {
		t.Fatal(err)
	}
	for _, B := range []*big.Int{big.NewInt(0), pairingGroup.N, new(big.Int).Lsh(pairingGroup.N, 1)} {
		if c.answer([]byte("salt"), B) == nil {
			t.Fatalf("accepted B = %x", B)
		}
	}
}

func TestRequestSignatureMatchesTheRouter(t *testing.T) {
	v, _ := loadVector(t)
	who, sec := whoSecret(strings.ToLower(v["router_key"]) + " ")
	if who != "key" || string(sec) != v["router_key"] {
		t.Fatalf("typed key: %q %q", who, sec)
	}
	who, _ = whoSecret(v["test_key"])
	if who != "test.1800000000" {
		t.Fatalf("test key signs as %q", who)
	}
	h := strings.Fields(signedHeader(v["test_key"], "GET", "/api/state", nil, 1700000000))
	if len(h) != 4 || h[0] != "test.1800000000" || h[1] != "1700000000" || len(h[3]) != 64 {
		t.Fatalf("header %v", h)
	}
	if !keyExpiry(v["test_key"]).Equal(time.Unix(1800000000, 0)) || !keyExpiry(v["router_key"]).IsZero() {
		t.Fatal("expiry")
	}
}
