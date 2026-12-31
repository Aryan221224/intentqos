// Talking to the router without sending its key: every request is signed (the Go side of intentqos/apiauth.py).
package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// whoSecret splits a key into who is asking and the secret that signs. A router key typed by a person signs as "key";
// a test key from the Operator Console (iqk1.test.<expiry>.<secret>) signs as "test.<expiry>".
func whoSecret(key string) (string, []byte) {
	if p := strings.Split(key, "."); len(p) == 4 && p[0] == "iqk1" {
		if s, err := hex.DecodeString(p[3]); err == nil {
			return p[1] + "." + p[2], s
		}
	}
	return "key", []byte(strings.ToUpper(strings.TrimSpace(key)))
}

func signedHeader(key, method, path string, body []byte, now int64) string {
	who, sec := whoSecret(key)
	nb := make([]byte, 8)
	_, _ = rand.Read(nb)
	nonce, ts := hex.EncodeToString(nb), strconv.FormatInt(now, 10)
	sum := sha256.Sum256(body)
	h := hmac.New(sha256.New, sec)
	h.Write([]byte(strings.Join([]string{method, path, ts, nonce, hex.EncodeToString(sum[:])}, "\n")))
	return who + " " + ts + " " + nonce + " " + hex.EncodeToString(h.Sum(nil))
}

// keyExpiry is when a test key stops working; the zero time for a router key.
func keyExpiry(key string) time.Time {
	if p := strings.Split(key, "."); len(p) == 4 && p[0] == "iqk1" {
		if t, err := strconv.ParseInt(p[2], 10, 64); err == nil {
			return time.Unix(t, 0)
		}
	}
	return time.Time{}
}

// callRouter sends one signed request to a router. A router has no clock of its own until it is online, so when it
// says that our time is off, the request is signed once more with the router's time.
func callRouter(c *http.Client, method, address, key string, body, out any) error {
	var raw []byte
	if body != nil {
		raw, _ = json.Marshal(body)
	}
	u, err := url.Parse(address)
	if err != nil {
		return err
	}
	now := time.Now().Unix()
	for try := 0; ; try++ {
		req, err := http.NewRequest(method, address, bytes.NewReader(raw))
		if err != nil {
			return err
		}
		req.Header.Set("Content-Type", "application/json")
		if key != "" {
			req.Header.Set("X-IQ-Auth", signedHeader(key, method, u.RequestURI(), raw, now))
		}
		r, err := c.Do(req)
		if err != nil {
			return err
		}
		b, _ := io.ReadAll(io.LimitReader(r.Body, 8<<20))
		_ = r.Body.Close()
		if r.StatusCode >= 300 {
			var e struct {
				Error string `json:"error"`
				Now   int64  `json:"now"`
			}
			_ = json.Unmarshal(b, &e)
			if e.Error == "clock" && e.Now > 0 && try == 0 {
				now = e.Now
				continue
			}
			if e.Error == "" {
				e.Error = fmt.Sprintf("HTTP %d", r.StatusCode)
			}
			return &apiError{r.StatusCode, e.Error}
		}
		if out != nil {
			return json.Unmarshal(b, out)
		}
		return nil
	}
}
