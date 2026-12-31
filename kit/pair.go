// Pairing a kit program with the Operator Console (the calls are described in controller/kit.py).
package main

import (
	"bytes"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"net/http"
	"strings"
	"sync"
	"time"
)

// firstMeeting is an HTTPS client for a console whose certificate we cannot check yet. It remembers the certificate it
// was shown first and refuses to talk to any other one; the pairing exchange then proves that this certificate is
// the console's own (kit/srp.go).
func firstMeeting() (*http.Client, func() []byte) {
	var mu sync.Mutex
	var seen []byte
	cfg := &tls.Config{MinVersion: tls.VersionTLS12,
		InsecureSkipVerify: true, //nolint:gosec // checked below and proved by the PIN exchange
		VerifyConnection: func(cs tls.ConnectionState) error {
			if len(cs.PeerCertificates) == 0 {
				return errors.New("the console sent no certificate")
			}
			fp := sha256.Sum256(cs.PeerCertificates[0].Raw)
			mu.Lock()
			defer mu.Unlock()
			if seen == nil {
				seen = fp[:]
			} else if !bytes.Equal(seen, fp[:]) {
				return errors.New("the console's certificate changed during pairing")
			}
			return nil
		}}
	return &http.Client{Timeout: 20 * time.Second, Transport: &http.Transport{TLSClientConfig: cfg, Proxy: nil}},
		func() []byte { mu.Lock(); defer mu.Unlock(); return seen }
}

// pairWithConsole proves the PIN to the console and gets its proof back, then sends `payload` and reads the answer
// into `out`. The PIN itself is never sent.
func pairWithConsole(httpsURL, pin string, payload, out any) error {
	base := strings.TrimRight(httpsURL, "/")
	pin = strings.NewReplacer(" ", "", "-", "").Replace(pin)
	c, certFP := firstMeeting()
	s, err := newSrpClient(pin)
	if err != nil {
		return err
	}
	var st struct {
		SID  string `json:"sid"`
		Salt string `json:"salt"`
		B    string `json:"B"`
	}
	if err := callJSON(c, "POST", base+"/v1/kit/pair/start", "", map[string]any{"A": s.A.Text(16)}, &st); err != nil {
		var ae *apiError
		if errors.As(err, &ae) && ae.Code == 404 {
			return errors.New("the Operator Console is an older version: use the console from the same kit as this program")
		}
		return err
	}
	salt, err := hex.DecodeString(st.Salt)
	B, ok := new(big.Int).SetString(st.B, 16)
	if err != nil || !ok {
		return errors.New("the console's answer is not valid")
	}
	if err := s.answer(salt, B); err != nil {
		return err
	}
	var fin struct {
		M2 string `json:"m2"`
	}
	if err := callJSON(c, "POST", base+"/v1/kit/pair/finish", "", map[string]any{"sid": st.SID, "m1": hex.EncodeToString(s.proof(certFP()))}, &fin); err != nil {
		return err
	}
	m2, _ := hex.DecodeString(fin.M2)
	if !s.check(m2) {
		return errors.New("this is not your Operator Console (it could not prove that it knows the PIN)")
	}
	body, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	var ans struct {
		Payload string `json:"payload"`
		MAC     string `json:"mac"`
	}
	if err := callJSON(c, "POST", base+"/v1/kit/pair", "", map[string]any{"sid": st.SID, "payload": string(body), "mac": s.mac("pair", body)}, &ans); err != nil {
		return err
	}
	if ans.MAC != s.mac("paired", []byte(ans.Payload)) {
		return errors.New("the console's answer was changed on the way")
	}
	if err := json.Unmarshal([]byte(ans.Payload), out); err != nil {
		return fmt.Errorf("the console's answer is not valid: %v", err)
	}
	return nil
}
