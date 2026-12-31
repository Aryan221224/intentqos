// Pairing without sending the PIN: SRP-6a (RFC 5054) with a 3072-bit group and SHA-256, the Go side of
// intentqos/srp.py. Both proofs cover the console's TLS certificate as this program saw it, so a fake console on the
// home network can neither learn the PIN nor relay the pairing.
package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"hash"
	"math/big"
)

const srpIdentity = "intentqos-kit"

// srpGroup is an SRP group with its hash. pairingGroup is the 3072-bit MODP group of RFC 3526 with g = 5.
type srpGroup struct {
	N, g, k *big.Int
	size    int
	newHash func() hash.Hash
}

func newSrpGroup(n string, g int64, h func() hash.Hash) *srpGroup {
	N, ok := new(big.Int).SetString(n, 16)
	if !ok {
		panic("srp: bad group")
	}
	G := &srpGroup{N: N, g: big.NewInt(g), size: (N.BitLen() + 7) / 8, newHash: h}
	G.k = G.hash(G.pad(N), G.pad(G.g))
	return G
}

var pairingGroup = newSrpGroup("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B"+
	"302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE6"+
	"49286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB9ED529077096966D"+
	"670C354E4ABC9804F1746C08CA18217C32905E462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"+
	"3995497CEA956AE515D2261898FA051015728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7D"+
	"B3970F85A6E1E4C7ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C"+
	"BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF", 5, sha256.New)

func (G *srpGroup) pad(x *big.Int) []byte { return x.FillBytes(make([]byte, G.size)) }

func (G *srpGroup) hash(parts ...[]byte) *big.Int {
	h := G.newHash()
	for _, p := range parts {
		h.Write(p)
	}
	return new(big.Int).SetBytes(h.Sum(nil))
}

func (G *srpGroup) x(salt []byte, identity, password string) *big.Int {
	h := G.newHash()
	h.Write([]byte(identity + ":" + password))
	return G.hash(salt, h.Sum(nil))
}

func (G *srpGroup) u(A, B *big.Int) *big.Int { return G.hash(G.pad(A), G.pad(B)) }

// clientSecret is (B - k*g^x) ^ (a + u*x) mod N.
func (G *srpGroup) clientSecret(B, a, x, u *big.Int) *big.Int {
	base := new(big.Int).Exp(G.g, x, G.N)
	base.Mul(base, G.k)
	base.Sub(B, base).Mod(base, G.N)
	e := new(big.Int).Mul(u, x)
	e.Add(e, a)
	return base.Exp(base, e, G.N)
}

type srpClient struct {
	G    *srpGroup
	pin  string
	a, A *big.Int
	B    *big.Int
	salt []byte
	K    []byte
	m1   []byte
}

func newSrpClient(pin string) (*srpClient, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return nil, err
	}
	c := &srpClient{G: pairingGroup, pin: pin, a: new(big.Int).SetBytes(b)}
	c.A = new(big.Int).Exp(c.G.g, c.a, c.G.N)
	return c, nil
}

func (c *srpClient) answer(salt []byte, B *big.Int) error {
	if B.Sign() <= 0 || B.Cmp(c.G.N) >= 0 {
		return errors.New("bad public value from the console")
	}
	c.salt, c.B = salt, B
	S := c.G.clientSecret(B, c.a, c.G.x(salt, srpIdentity, c.pin), c.G.u(c.A, B))
	k := sha256.Sum256(c.G.pad(S))
	c.K = k[:]
	return nil
}

func srpProof(key []byte, who string, parts ...[]byte) []byte {
	h := hmac.New(sha256.New, key)
	h.Write([]byte(who))
	var n [4]byte
	for _, p := range parts {
		binary.BigEndian.PutUint32(n[:], uint32(len(p)))
		h.Write(n[:])
		h.Write(p)
	}
	return h.Sum(nil)
}

// proof shows that we know the PIN and which certificate we saw.
func (c *srpClient) proof(certFP []byte) []byte {
	c.m1 = srpProof(c.K, "client", c.salt, c.G.pad(c.A), c.G.pad(c.B), certFP)
	return c.m1
}

func (c *srpClient) check(m2 []byte) bool {
	return hmac.Equal(srpProof(c.K, "server", c.m1), m2)
}

func (c *srpClient) mac(purpose string, body []byte) string {
	return hex.EncodeToString(srpProof(c.K, purpose, body))
}
