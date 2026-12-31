/*
 * iq-capture -- header-only flow accounting for IntentQoS on routers.
 *
 * Replaces the engine's Python capture loop on low-power gateways. Packets are read from a
 * TPACKET_V3 memory-mapped ring (no per-packet system call); a classic BPF filter truncates
 * every packet to SNAPLEN bytes inside the kernel, so payload never reaches user space.
 * Only Ethernet/VLAN, IPv4/IPv6 and TCP/UDP header fields are parsed.
 *
 * Per flow it keeps exactly the aggregates the Python FlowTable keeps (counts, byte sums, sums of
 * squares, maxima, inter-arrival sums, small/large counts, the first 16 packets), so the engine's
 * features and model are unchanged.
 *
 * Experience fields (IntentQoS 2.0), also header-only:
 *   - ECN codepoints (ECT(0), ECT(1) = L4S, CE) and the highest DSCP the LAN device sent,
 *   - TCP retransmissions (or reordering) per direction, from sequence numbers,
 *   - passive RTT from TCP timestamps (ePPing method), split at the router into the internet part
 *     (router -> server -> router) and the LAN part (router -> device -> router),
 *   - QUIC spin-bit RTT (RFC 9000 s17.4: one public header bit meant for passive observers),
 *   - video-frame bursts per direction (header-only call-quality estimate).
 *
 * Kernel flow engine (-e OBJ): instead of reading packets, load iq-flow.bpf.o into the kernel (LAN ingress and
 * egress), which keeps the same aggregates there. With -M it also applies the engine's class decisions (mark,
 * priority, DSCP; WAN egress too), for flows that bypass netfilter, which otherwise does that. This helper then reads the flow map once per window and
 * prints the same lines, so the engine cannot tell the two modes apart except by speed. The programs are loaded
 * and attached with plain system calls: neither tc nor libbpf is needed on the router. From Linux 6.6 on they hang
 * on this process (TCX links) and go when it goes, however it ends; on older kernels (-x: always) they are filters
 * of the clsact queue, which needs the cls_bpf module (kmod-sched-bpf).
 *
 * Protocol on stdin/stdout (driven by intentqos/capture.py: HelperCapture):
 *   engine -> helper   "R\n"                      close the current 0.5 s window
 *                      "M <fam> <lan> <remote> <proto> <lport> <rport> <tin>\n"   class verdict (-M; tin 255 = none)
 *                      "P <mark_dscp> <prio0> <dscp0> <prio1> <dscp1> ...\n"       per-class priority/DSCP (-M)
 *                      "C\n"                                                        clear all verdicts (-M)
 *   helper -> engine   "W <flow fields...>\n"    one line per live flow (its closed window)
 *                      "X <fam> <lan> <remote> <proto> <lport> <rport>\n"  flow expired
 *                      "E <packets> <bytes> <kernel_packets> <kernel_drops> <flows> <overflow>\n"
 *
 * Delay probes (-P): asks the reflectors for the time (ICMP timestamp; an echo where the network lets those through only;
 * ICMPv6 echo; a name or a connection where it lets no ping through) at the pace the engine sets and writes one line per answer.
 * One small process instead of three threads of the engine.
 *   engine -> helper   "I <ms>"  pace, at once    "N <reflector> <u|d|r> <ms>"  its normal delay    "S <ms>"  a jump this
 *                      far above normal, twice in a row, writes one byte to the alarm pipe (-A FD)
 *                      "F"  another line: forget what is normal and who gave timestamps
 *   helper -> engine   "ok <v4> <v6>" once        "s <monotonic s> <reflector> <rtt> <up|-> <down|->"
 *                      "i <reflector> <t|e|6|d|c> <sent> <received>" once a second   (how it answers: timestamp, echo, ICMPv6
 *                      echo, DNS, connection)
 * With -W DEV (or "W <dev>" later) it also reads the byte counter of that interface every 10 ms while the probes are quick
 * (a tenth of the time of the probes otherwise): packets that come back to back show how fast the line is.
 *   helper -> engine   "b <monotonic s> <most in any 80 ms> <what was kept up for 160 ms> <in the last 80 ms> <still>"   (kbit/s,
 *                      since the last such line; still: the longest time in it, in ms, in which a busy line brought next to nothing.
 *                      Ten a second at most, one more as soon as it moves again after 40 ms; none while next to nothing arrives)
 *
 * Build:  cc -O2 -Wall -o iq-capture iq-capture.c                       (host)
 *         zig cc -target aarch64-linux-musl -O2 -static -s -o iq-capture.aarch64 iq-capture.c   (router, static;
 *         arm-linux-musleabihf, mipsel-linux-musleabi and x86_64-linux-musl for the other three)
 * Usage:  iq-capture -i br-lan -n 192.168.1.0/24 -n fd00::/64 [-t 30]
 *         iq-capture -e /usr/lib/intentqos/iq-flow.bpf.o [-M -w eth0] -i br-lan -n 192.168.1.0/24   (kernel engine)
 *         iq-capture -C                                       (takes out the filters a killed kernel engine left)
 *         iq-capture -P [-m ts|echo] [-I MS] [-A FD] [-W eth0] 1.1.1.1 8.8.8.8 2606:4700:4700::1111      (delay probes)
 * Licence: MIT (same as IntentQoS).
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/filter.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <linux/bpf.h>
#include <linux/pkt_cls.h>
#include <linux/pkt_sched.h>
#include <linux/rtnetlink.h>
#include <netinet/in.h>
#include <netinet/icmp6.h>
#include <netinet/ip_icmp.h>
#include <netinet/tcp.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#include "iq-flow.h"

#define SNAPLEN 96
#define EARLY_N 16
#define TABLE_SIZE 8192            /* power of two */
#define MAX_FLOWS 4096
#define RING_BLOCK (1 << 18)       /* 256 KiB */
#define BLOCK_NR 8                 /* 2 MiB ring */
#define FRAME_SIZE 2048
#define VID_MIN 200                /* bytes: packets this large can carry video */
#define VID_GAP 0.004              /* s: a gap this long between video-size packets starts a new frame */
#define TS_MAX_AGE 3.0             /* s: an unanswered timestamp sample is dropped after this */
#define TS_SLOTS 16                /* outstanding timestamp samples kept per direction */
#define TS_GAP_MIN 0.002           /* s: samples are spaced at least this far apart (ePPing rate limit) ... */
#define TS_GAP_MAX 0.064           /* ... and at most this: 16 slots then cover a 1 s round trip */

struct key {
    uint8_t fam, proto;
    uint16_t lport, rport, pad;
    uint8_t lan[16], rem[16];
};

struct win {
    uint64_t pk_up, by_up, sq_up, mx_up, pk_dn, by_dn, sq_dn, mx_dn, small, large, iat_n_up, iat_n_dn;
    double iat_s_up, iat_q_up, iat_s_dn, iat_q_dn;
    uint64_t ect0, ect1, ce, retx_up, retx_dn, rw_n, rl_n, fr_up, fr_dn, sp_n;
    double rw_s, rw_min, rw_max, rl_s, rl_min, rl_max, sp_s;
    unsigned dscp_up;              /* 255 = none seen this window */
};

struct flow {
    uint8_t used;                  /* 0 empty, 1 live, 2 tombstone */
    struct key k;
    double first, last, last_up, last_dn;
    uint64_t pk_up, pk_dn, by_up, by_dn;
    struct win w;
    float e_t[EARLY_N];
    uint16_t e_size[EARLY_N];
    uint8_t e_dir[EARLY_N], early_n, early_sent, syn, fin;
    uint32_t seq_hi_up, seq_hi_dn, tsu_v[TS_SLOTS], tsd_v[TS_SLOTS], last_tsv_up, last_tsv_dn, last_ecr_up, last_ecr_dn;
    uint8_t seq_ok_up, seq_ok_dn, spin_seen, spin_last;
    double tsu_t[TS_SLOTS], tsd_t[TS_SLOTS], spin_t, vid_up, vid_dn;
    double ts_next_up, ts_next_dn, ts_gap_up, ts_gap_dn;   /* sample spacing: about a sixteenth of the RTT */
    uint32_t seen;                 /* kernel mode: the roll that last found this flow in the kernel map */
};

struct net { int fam; uint8_t addr[16]; int plen; };

static struct flow *tab;
static int nflows, ntomb;
static uint64_t packets, bytes_total, overflow, kpk, kdrop;
static struct net nets[32];
static int nnets;
static double idle_timeout = 30.0;
static volatile sig_atomic_t stop;

static double mono(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static double realt(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return t.tv_sec + t.tv_nsec / 1e9; }

static int parse_net(const char *s, struct net *n) {
    char buf[64]; const char *slash = strchr(s, '/');
    if (!slash || (size_t)(slash - s) >= sizeof buf) return -1;
    memcpy(buf, s, slash - s); buf[slash - s] = 0;
    n->plen = atoi(slash + 1);
    memset(n->addr, 0, 16);
    if (inet_pton(AF_INET, buf, n->addr) == 1) { n->fam = 4; return n->plen <= 32 ? 0 : -1; }
    if (inet_pton(AF_INET6, buf, n->addr) == 1) { n->fam = 6; return n->plen <= 128 ? 0 : -1; }
    return -1;
}

static int in_net(int fam, const uint8_t *a) {
    for (int i = 0; i < nnets; i++) {
        if (nets[i].fam != fam) continue;
        int full = nets[i].plen / 8, rem = nets[i].plen % 8;
        if (memcmp(a, nets[i].addr, full)) continue;
        if (rem) { uint8_t m = (uint8_t)(0xFF << (8 - rem)); if ((a[full] & m) != (nets[i].addr[full] & m)) continue; }
        return 1;
    }
    return 0;
}

static uint32_t hash_key(const struct key *k) {
    uint32_t v[sizeof *k / 4], h = 2166136261u; memcpy(v, k, sizeof v);
    for (size_t i = 0; i < sizeof v / sizeof *v; i++) { h = (h ^ v[i]) * 0x9E3779B1u; h ^= h >> 15; }
    return h;
}

static void rebuild(void) {
    struct flow *old = tab;
    tab = calloc(TABLE_SIZE, sizeof *tab);
    if (!tab) { perror("calloc"); exit(1); }
    ntomb = 0;
    for (int i = 0; i < TABLE_SIZE; i++) {
        if (old[i].used != 1) continue;
        uint32_t h = hash_key(&old[i].k) & (TABLE_SIZE - 1);
        while (tab[h].used) h = (h + 1) & (TABLE_SIZE - 1);
        tab[h] = old[i];
    }
    free(old);
}

static struct flow *lookup(const struct key *k, double now) {
    uint32_t h = hash_key(k) & (TABLE_SIZE - 1);
    int tomb = -1;
    for (int n = 0; n < TABLE_SIZE; n++) {
        struct flow *f = &tab[h];
        if (f->used == 0) break;
        if (f->used == 2) { if (tomb < 0) tomb = (int)h; }
        else if (!memcmp(&f->k, k, sizeof *k)) return f;
        h = (h + 1) & (TABLE_SIZE - 1);
    }
    if (nflows >= MAX_FLOWS) { overflow++; return NULL; }
    struct flow *f = tomb >= 0 ? &tab[tomb] : &tab[h];
    if (tomb >= 0) ntomb--;
    memset(f, 0, sizeof *f);
    f->used = 1; f->k = *k; f->first = f->last = now; f->w.dscp_up = 255;
    nflows++;
    return f;
}

static void account(const uint8_t *b, unsigned caplen, unsigned wirelen, double now) {
    (void)wirelen;
    if (caplen < 14) return;
    unsigned off = 14, etype = (b[12] << 8) | b[13];
    while ((etype == 0x8100 || etype == 0x88A8) && caplen >= off + 4) { etype = (b[off + 2] << 8) | b[off + 3]; off += 4; }
    uint8_t src[16] = {0}, dst[16] = {0}; int fam; unsigned proto, l4, iplen, tos; int frag = 0;
    if (etype == 0x0800) {
        if (caplen < off + 20) return;
        unsigned ihl = (b[off] & 0x0F) * 4;
        tos = b[off + 1];
        iplen = (b[off + 2] << 8) | b[off + 3];
        frag = ((b[off + 6] & 0x1F) << 8) | b[off + 7];
        proto = b[off + 9];
        memcpy(src, b + off + 12, 4); memcpy(dst, b + off + 16, 4);
        l4 = off + ihl; fam = 4;
    } else if (etype == 0x86DD) {
        if (caplen < off + 40) return;
        iplen = ((b[off + 4] << 8) | b[off + 5]) + 40;
        tos = ((b[off] & 0x0F) << 4) | (b[off + 1] >> 4);
        proto = b[off + 6];
        memcpy(src, b + off + 8, 16); memcpy(dst, b + off + 24, 16);
        l4 = off + 40; fam = 6;
        /* extension headers as in capture.py: hop-by-hop, routing, fragment, AH, destination options */
        for (int hops = 0; (proto == 0 || proto == 43 || proto == 44 || proto == 51 || proto == 60) &&
                           caplen >= l4 + 8 && hops < 4; hops++) {
            unsigned nxt = b[l4];
            if (proto == 44) { frag = ((b[l4 + 2] << 8) | b[l4 + 3]) & 0xFFF8; l4 += 8; }
            else if (proto == 51) l4 += (b[l4 + 1] + 2) * 4;
            else l4 += (b[l4 + 1] + 1) * 8;
            proto = nxt;
        }
    } else return;
    unsigned sport = 0, dport = 0, flags = 0;
    uint32_t seq = 0, tsval = 0, tsecr = 0; int paylen = -1, spin = -1;
    if (!frag && (proto == 6 || proto == 17) && caplen >= l4 + 4) {
        sport = (b[l4] << 8) | b[l4 + 1]; dport = (b[l4 + 2] << 8) | b[l4 + 3];
        if (proto == 6 && caplen >= l4 + 14) flags = b[l4 + 13];
        if (proto == 6 && caplen >= l4 + 13) {
            unsigned doff = (b[l4 + 12] >> 4) * 4;
            seq = ((uint32_t)b[l4 + 4] << 24) | ((uint32_t)b[l4 + 5] << 16) | ((uint32_t)b[l4 + 6] << 8) | b[l4 + 7];
            paylen = (int)iplen - (int)(l4 - off) - (int)doff;
            unsigned i = l4 + 20, end = l4 + doff;
            if (end > caplen) end = caplen;
            while (doff >= 20 && i < end) {               /* TCP options: find the timestamp option (kind 8) */
                unsigned kind = b[i];
                if (kind == 0) break;
                if (kind == 1) { i++; continue; }
                if (i + 1 >= end) break;
                unsigned len = b[i + 1];
                if (len < 2) break;
                if (kind == 8 && len == 10 && i + 10 <= end) {
                    tsval = ((uint32_t)b[i + 2] << 24) | ((uint32_t)b[i + 3] << 16) | ((uint32_t)b[i + 4] << 8) | b[i + 5];
                    tsecr = ((uint32_t)b[i + 6] << 24) | ((uint32_t)b[i + 7] << 16) | ((uint32_t)b[i + 8] << 8) | b[i + 9];
                    break;
                }
                i += len;
            }
        }
        if (proto == 17 && (sport == 443 || dport == 443) && caplen >= l4 + 9) {
            unsigned q = b[l4 + 8];                       /* QUIC public flags: short header + fixed bit */
            if (!(q & 0x80) && (q & 0x40)) spin = (q >> 5) & 1;
        }
    }
    int s_lan = in_net(fam, src), d_lan = in_net(fam, dst);
    if (s_lan == d_lan) return;                          /* LAN<->LAN or transit */
    int up = s_lan;
    struct key k; memset(&k, 0, sizeof k);
    k.fam = (uint8_t)fam; k.proto = (uint8_t)proto;
    memcpy(k.lan, up ? src : dst, 16); memcpy(k.rem, up ? dst : src, 16);
    k.lport = (uint16_t)(up ? sport : dport); k.rport = (uint16_t)(up ? dport : sport);
    struct flow *f = lookup(&k, now);
    packets++; bytes_total += iplen;
    if (!f) return;
    f->last = now;
    struct win *w = &f->w;
    uint64_t sz = iplen;
    if (up) {
        f->pk_up++; f->by_up += sz; w->pk_up++; w->by_up += sz; w->sq_up += sz * sz; if (sz > w->mx_up) w->mx_up = sz;
        if (f->last_up > 0) { double d = now - f->last_up; w->iat_n_up++; w->iat_s_up += d; w->iat_q_up += d * d; }
        f->last_up = now;
    } else {
        f->pk_dn++; f->by_dn += sz; w->pk_dn++; w->by_dn += sz; w->sq_dn += sz * sz; if (sz > w->mx_dn) w->mx_dn = sz;
        if (f->last_dn > 0) { double d = now - f->last_dn; w->iat_n_dn++; w->iat_s_dn += d; w->iat_q_dn += d * d; }
        f->last_dn = now;
    }
    if (sz < 300) w->small++; else if (sz > 1200) w->large++;
    unsigned ecn = tos & 3;
    if (ecn == 2) w->ect0++; else if (ecn == 1) w->ect1++; else if (ecn == 3) w->ce++;
    if (up && (w->dscp_up == 255 || (tos >> 2) > w->dscp_up)) w->dscp_up = tos >> 2;   /* highest DSCP the device sent */
    if (sz >= VID_MIN) {                                  /* video frames = bursts of large packets */
        double *lv = up ? &f->vid_up : &f->vid_dn;
        if (*lv == 0 || now - *lv > VID_GAP) { if (up) w->fr_up++; else w->fr_dn++; }
        *lv = now;
    }
    if (paylen > 0) {                                     /* retransmission (or reordering): no new data */
        uint32_t e = seq + (uint32_t)paylen;
        uint32_t *hi = up ? &f->seq_hi_up : &f->seq_hi_dn; uint8_t *ok = up ? &f->seq_ok_up : &f->seq_ok_dn;
        if (*ok && (int32_t)(e - *hi) <= 0) { if (up) w->retx_up++; else w->retx_dn++; }
        else { *hi = e; *ok = 1; }
    }
    if (tsval) {                                          /* passive RTT from TCP timestamps (ePPing) */
        uint32_t *mine_v = up ? f->tsu_v : f->tsd_v, *their_v = up ? f->tsd_v : f->tsu_v;
        double *mine_t = up ? f->tsu_t : f->tsd_t, *their_t = up ? f->tsd_t : f->tsu_t;
        double *their_gap = up ? &f->ts_gap_dn : &f->ts_gap_up;
        uint32_t *echoed = up ? &f->last_ecr_up : &f->last_ecr_dn;
        int again = *echoed == tsecr; *echoed = tsecr;     /* (a run of packets echoes the same stamp) */
        /* 1. does this packet echo a stamp the other side sent? (up: device echoes server = LAN RTT) */
        for (int i = 0; i < TS_SLOTS && !again; i++) {
            if (!their_v[i]) continue;
            if (now - their_t[i] > TS_MAX_AGE) { their_v[i] = 0; continue; }
            if (their_v[i] != tsecr) continue;
            double t0 = their_t[i], ms = (now - t0) * 1000.0;
            if (up) { w->rl_n++; w->rl_s += ms; if (w->rl_n == 1 || ms < w->rl_min) w->rl_min = ms; if (ms > w->rl_max) w->rl_max = ms; }
            else    { w->rw_n++; w->rw_s += ms; if (w->rw_n == 1 || ms < w->rw_min) w->rw_min = ms; if (ms > w->rw_max) w->rw_max = ms; }
            for (int j = 0; j < TS_SLOTS; j++) if (their_v[j] && their_t[j] <= t0) their_v[j] = 0;   /* and older ones */
            double g = ms / 1000.0 / TS_SLOTS;              /* space samples so the slots span two round trips */
            *their_gap = g < TS_GAP_MIN ? TS_GAP_MIN : g > TS_GAP_MAX ? TS_GAP_MAX : g;
            break;
        }
        /* 2. remember the first packet carrying a new stamp of this side, at most one per gap (a later packet with the
         * same stamp must not stand in for it: the answer would belong to the first) */
        uint32_t *last = up ? &f->last_tsv_up : &f->last_tsv_dn; int fresh = tsval != *last; *last = tsval;
        double *next = up ? &f->ts_next_up : &f->ts_next_dn, *gap = up ? &f->ts_gap_up : &f->ts_gap_dn;
        if (*gap == 0) *gap = TS_GAP_MIN;
        if (fresh && now >= *next) {
            int slot = -1, oldest = 0;
            for (int i = 0; i < TS_SLOTS; i++) {
                if (!mine_v[i]) { slot = i; break; }
                if (mine_t[i] < mine_t[oldest]) oldest = i;
            }
            if (slot < 0) {                                 /* all slots busy: the RTT is longer than they span */
                slot = oldest;
                *gap = *gap * 2 > TS_GAP_MAX ? TS_GAP_MAX : *gap * 2;
            }
            mine_v[slot] = tsval; mine_t[slot] = now;
            *next = now + *gap;
        }
    }
    if (spin >= 0 && !up) {                               /* QUIC spin bit edges, server -> device */
        if (f->spin_seen && spin != f->spin_last) {
            double ms = (now - f->spin_t) * 1000.0;
            if (ms >= 1.0 && ms <= 2000.0) { w->sp_n++; w->sp_s += ms; }
        }
        if (!f->spin_seen || spin != f->spin_last) { f->spin_t = now; f->spin_last = (uint8_t)spin; f->spin_seen = 1; }
    }
    if (f->early_n < EARLY_N) {
        f->e_t[f->early_n] = (float)(now - f->first); f->e_size[f->early_n] = (uint16_t)(sz > 65535 ? 65535 : sz);
        f->e_dir[f->early_n] = (uint8_t)up; f->early_n++;
    }
    if (flags & 0x02) f->syn = 1;
    if (flags & 0x05) f->fin = 1;
}

static void addr_str(int fam, const uint8_t *a, char *out) { inet_ntop(fam == 4 ? AF_INET : AF_INET6, a, out, INET6_ADDRSTRLEN); }

static void emit_flow(FILE *o, struct flow *f, const char *la, const char *ra) {
    struct win *w = &f->w;
    fprintf(o, "W %u %s %s %u %u %u %.6f %.6f %llu %llu %llu %llu "
               "%llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %.9g %.9g %llu %.9g %.9g %u %u",
            f->k.fam, la, ra, f->k.proto, f->k.lport, f->k.rport, f->first, f->last,
            (unsigned long long)f->pk_up, (unsigned long long)f->pk_dn, (unsigned long long)f->by_up, (unsigned long long)f->by_dn,
            (unsigned long long)w->pk_up, (unsigned long long)w->by_up, (unsigned long long)w->sq_up, (unsigned long long)w->mx_up,
            (unsigned long long)w->pk_dn, (unsigned long long)w->by_dn, (unsigned long long)w->sq_dn, (unsigned long long)w->mx_dn,
            (unsigned long long)w->small, (unsigned long long)w->large,
            (unsigned long long)w->iat_n_up, w->iat_s_up, w->iat_q_up, (unsigned long long)w->iat_n_dn, w->iat_s_dn, w->iat_q_dn,
            f->syn, f->fin);
    fprintf(o, " %llu %llu %llu %u %llu %llu %llu %.3f %.3f %.3f %llu %.3f %.3f %.3f %llu %llu %llu %.3f",
            (unsigned long long)w->ect0, (unsigned long long)w->ect1, (unsigned long long)w->ce, w->dscp_up,
            (unsigned long long)w->retx_up, (unsigned long long)w->retx_dn,
            (unsigned long long)w->rw_n, w->rw_s, w->rw_min, w->rw_max,
            (unsigned long long)w->rl_n, w->rl_s, w->rl_min, w->rl_max,
            (unsigned long long)w->fr_up, (unsigned long long)w->fr_dn, (unsigned long long)w->sp_n, w->sp_s);
    if (f->early_n != f->early_sent) {
        fprintf(o, " %u", f->early_n);
        for (int j = 0; j < f->early_n; j++) fprintf(o, " %.6f %u %u", f->e_t[j], f->e_size[j], f->e_dir[j]);
        f->early_sent = f->early_n;
    } else fputs(" -", o);
    fputc('\n', o);
    memset(w, 0, sizeof *w);
    w->dscp_up = 255;
}

static void roll(FILE *o, double now) {
    char la[INET6_ADDRSTRLEN], ra[INET6_ADDRSTRLEN];
    for (int i = 0; i < TABLE_SIZE; i++) {
        struct flow *f = &tab[i];
        if (f->used != 1) continue;
        addr_str(f->k.fam, f->k.lan, la); addr_str(f->k.fam, f->k.rem, ra);
        emit_flow(o, f, la, ra);
        double idle = now - f->last;
        if (idle > idle_timeout || (f->fin && idle > 3.0)) {
            fprintf(o, "X %u %s %s %u %u %u\n", f->k.fam, la, ra, f->k.proto, f->k.lport, f->k.rport);
            f->used = 2; nflows--; ntomb++;
        }
    }
    if (ntomb > TABLE_SIZE / 4) rebuild();
    fprintf(o, "E %llu %llu %llu %llu %d %llu\n", (unsigned long long)packets, (unsigned long long)bytes_total,
            (unsigned long long)kpk, (unsigned long long)kdrop, nflows, (unsigned long long)overflow);
    fflush(o);
}

/* ------------------------------------------------------------------------------------ kernel flow engine */
static const char *bpf_obj, *wan_if, *lan_if;
static int fd_flows = -1, fd_verdict = -1, fd_cfg = -1, fd_stats = -1;
static struct iq_cfg kcfg;
static uint32_t rolls;
static int ncpu;                                        /* possible CPUs (per-CPU map values) */
static long sys_bpf(int cmd, union bpf_attr *a) { return syscall(__NR_bpf, cmd, a, sizeof *a); }
static int bpf_elem(int cmd, int fd, const void *k, void *v, uint64_t flags) {
    union bpf_attr a; memset(&a, 0, sizeof a);
    a.map_fd = (uint32_t)fd; a.key = (uint64_t)(uintptr_t)k; a.value = (uint64_t)(uintptr_t)v; a.flags = flags;
    return (int)sys_bpf(cmd, &a);
}
static int bpf_next(int fd, const void *k, void *next) {
    union bpf_attr a; memset(&a, 0, sizeof a);
    a.map_fd = (uint32_t)fd; a.key = (uint64_t)(uintptr_t)k; a.next_key = (uint64_t)(uintptr_t)next;
    return (int)sys_bpf(BPF_MAP_GET_NEXT_KEY, &a);
}

/* The maps of iq-flow.bpf.c (its definitions there and these must agree). */
static struct { const char *name; uint32_t type, key, val, max; int fd; } maps[] = {
    { "iq_flows", BPF_MAP_TYPE_LRU_HASH, sizeof(struct iq_key), sizeof(struct iq_val), IQ_MAX_FLOWS, -1 },
    { "iq_verdict", BPF_MAP_TYPE_HASH, sizeof(struct iq_key), 4, IQ_MAX_FLOWS, -1 },
    { "iq_cfg", BPF_MAP_TYPE_ARRAY, 4, sizeof(struct iq_cfg), 1, -1 },
    { "iq_stats", BPF_MAP_TYPE_PERCPU_ARRAY, 4, sizeof(struct iq_stats), 1, -1 },
    { "iq_zero", BPF_MAP_TYPE_ARRAY, 4, sizeof(struct iq_val), 1, -1 },
    { "iq_scratch", BPF_MAP_TYPE_PERCPU_ARRAY, 4, sizeof(struct iq_scratch), 1, -1 },
};
#define NMAPS (sizeof maps / sizeof *maps)

static int map_fd(const char *name) {                   /* made when it is first asked for */
    for (size_t i = 0; i < NMAPS; i++) {
        if (strcmp(maps[i].name, name)) continue;
        if (maps[i].fd < 0) {
            union bpf_attr a; memset(&a, 0, sizeof a);
            a.map_type = maps[i].type; a.key_size = maps[i].key; a.value_size = maps[i].val; a.max_entries = maps[i].max;
            snprintf(a.map_name, sizeof a.map_name, "%s", name);
            maps[i].fd = (int)sys_bpf(BPF_MAP_CREATE, &a);
        }
        return maps[i].fd;
    }
    errno = ENOENT;
    return -1;
}

static uint8_t *elf; static size_t elf_len;

static int elf_open(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC); struct stat st;
    if (fd < 0 || fstat(fd, &st)) { fprintf(stderr, "%s: %s\n", path, strerror(errno)); if (fd >= 0) close(fd); return -1; }
    elf_len = (size_t)st.st_size; elf = mmap(NULL, elf_len, PROT_READ, MAP_PRIVATE, fd, 0); close(fd);
    const uint16_t one = 1; const uint8_t mine = *(const uint8_t *)&one ? ELFDATA2LSB : ELFDATA2MSB;
    if (elf == MAP_FAILED || elf_len < sizeof(Elf64_Ehdr) || memcmp(elf, ELFMAG, SELFMAG) || elf[EI_CLASS] != ELFCLASS64 ||
        elf[EI_DATA] != mine || ((Elf64_Ehdr *)elf)->e_machine != 247 /* EM_BPF */) {
        fprintf(stderr, "%s is no BPF object for this machine\n", path); return -1;
    }
    return 0;
}

static const Elf64_Shdr *section(unsigned i) {
    const Elf64_Ehdr *h = (const Elf64_Ehdr *)elf;
    if (i >= h->e_shnum || h->e_shoff + (uint64_t)(i + 1) * sizeof(Elf64_Shdr) > elf_len) return NULL;
    const Elf64_Shdr *s = (const Elf64_Shdr *)(elf + h->e_shoff) + i;
    return s->sh_type == SHT_NOBITS || s->sh_offset + s->sh_size > elf_len ? NULL : s;
}
static const char *str_at(const Elf64_Shdr *tab, uint32_t off) {
    return tab && off < tab->sh_size && memchr(elf + tab->sh_offset + off, 0, tab->sh_size - off) ? (const char *)elf + tab->sh_offset + off : "";
}

/* Load the program in section `name`; the kernel checks it once, however many interfaces it is then attached to. */
static int prog_load(const char *name) {
    const Elf64_Ehdr *h = (const Elf64_Ehdr *)elf;
    const Elf64_Shdr *names = section(h->e_shstrndx), *text = NULL; unsigned at = 0;
    for (unsigned i = 1; i < h->e_shnum && !text; i++) {
        const Elf64_Shdr *s = section(i);
        if (s && s->sh_type == SHT_PROGBITS && !strcmp(str_at(names, s->sh_name), name)) { text = s; at = i; }
    }
    if (!text) { fprintf(stderr, "no program %s in %s\n", name, bpf_obj); return -1; }
    size_t n = text->sh_size / sizeof(struct bpf_insn);
    struct bpf_insn *code = malloc(text->sh_size); if (!code) return -1;
    memcpy(code, elf + text->sh_offset, text->sh_size);
    for (unsigned i = 1; i < h->e_shnum; i++) {           /* where the program names a map, put the map's number */
        const Elf64_Shdr *r = section(i);
        if (!r || r->sh_type != SHT_REL || r->sh_info != at) continue;
        const Elf64_Shdr *sym = section(r->sh_link), *str = sym ? section(sym->sh_link) : NULL;
        const Elf64_Rel *e = (const Elf64_Rel *)(elf + r->sh_offset);
        for (size_t j = 0; sym && j < r->sh_size / sizeof *e; j++) {
            size_t k = e[j].r_offset / sizeof *code, sy = ELF64_R_SYM(e[j].r_info);
            if (k + 1 >= n || sy >= sym->sh_size / sizeof(Elf64_Sym) || code[k].code != (BPF_LD | BPF_IMM | BPF_DW)) { free(code); return -1; }
            const char *m = str_at(str, ((const Elf64_Sym *)(elf + sym->sh_offset))[sy].st_name);
            int fd = map_fd(m);
            if (fd < 0) { fprintf(stderr, "map %s: %s\n", m, strerror(errno)); free(code); return -1; }
            code[k].src_reg = BPF_PSEUDO_MAP_FD; code[k].imm = fd; code[k + 1].imm = 0;
        }
    }
    union bpf_attr a; memset(&a, 0, sizeof a);
    a.prog_type = BPF_PROG_TYPE_SCHED_CLS; a.insn_cnt = (uint32_t)n; a.insns = (uint64_t)(uintptr_t)code;
    a.license = (uint64_t)(uintptr_t)"Dual MIT/GPL";
    snprintf(a.prog_name, sizeof a.prog_name, "iq_%s", name + 3);
    int fd = (int)sys_bpf(BPF_PROG_LOAD, &a);
    if (fd < 0) {
        int why = errno;
        static char log[1 << 16];                           /* the kernel's reason: its last line */
        a.log_buf = (uint64_t)(uintptr_t)log; a.log_size = sizeof log; a.log_level = why == EACCES || why == EINVAL;
        if (a.log_level) sys_bpf(BPF_PROG_LOAD, &a);
        size_t l = strlen(log); while (l && log[l - 1] == '\n') log[--l] = 0;
        char *last = strrchr(log, '\n');
        fprintf(stderr, "the kernel refuses %s: %s %s\n", name, strerror(why), last ? last + 1 : log);
    }
    free(code);
    return fd;
}

#define IQ_PRIO (7u << 16)
#define IQ_NAME "iq:"                                   /* our filters are called iq:tc_up and so on */
static int ours(const struct nlmsghdr *m) {
    const struct tcmsg *t = NLMSG_DATA(m); int bpf = 0, l = (int)m->nlmsg_len - (int)NLMSG_LENGTH(sizeof *t);
    if ((t->tcm_info & 0xffff0000u) != IQ_PRIO) return 0;
    for (const struct rtattr *r = (const struct rtattr *)((const char *)t + NLMSG_ALIGN(sizeof *t)); RTA_OK(r, l); r = RTA_NEXT(r, l)) {
        if (r->rta_type == TCA_KIND) bpf = !strcmp(RTA_DATA(r), "bpf");
        if (r->rta_type != TCA_OPTIONS || !bpf) continue;
        int k = (int)RTA_PAYLOAD(r);
        for (const struct rtattr *o = RTA_DATA(r); RTA_OK(o, k); o = RTA_NEXT(o, k))
            if (o->rta_type == TCA_BPF_NAME && (!strncmp(RTA_DATA(o), IQ_NAME, 3) || strstr(RTA_DATA(o), "iq-flow"))) return 1;
    }
    return 0;
}

/* One request to the kernel's traffic control; 0 or -errno. A listing (NLM_F_DUMP) answers 1 if a filter of ours is in it. */
static int tc_ask(int type, int flags, int ifindex, uint32_t parent, uint32_t handle, uint32_t info, const char *kind, int prog, const char *name) {
    static int nl = -1; static uint32_t seq; int found = 0;
    if (nl < 0 && (nl = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE)) < 0) return -errno;
    struct { struct nlmsghdr n; struct tcmsg t; char b[256]; } q; memset(&q, 0, sizeof q);
    q.n.nlmsg_type = (uint16_t)type; q.n.nlmsg_flags = (uint16_t)(NLM_F_REQUEST | NLM_F_ACK | flags); q.n.nlmsg_seq = ++seq;
    q.t.tcm_family = AF_UNSPEC; q.t.tcm_ifindex = ifindex; q.t.tcm_parent = parent; q.t.tcm_handle = handle; q.t.tcm_info = info;
    char *p = q.b;
#define PUT(type_, data, len) do { struct rtattr *r = (struct rtattr *)p; r->rta_type = (uint16_t)(type_); r->rta_len = (uint16_t)RTA_LENGTH(len); \
        memcpy(RTA_DATA(r), data, len); p += RTA_ALIGN(r->rta_len); } while (0)
    if (kind) PUT(TCA_KIND, kind, strlen(kind) + 1);
    if (prog >= 0) {
        struct rtattr *o = (struct rtattr *)p; o->rta_type = TCA_OPTIONS; p += RTA_LENGTH(0);
        uint32_t fd = (uint32_t)prog, direct = TCA_BPF_FLAG_ACT_DIRECT;
        PUT(TCA_BPF_FD, &fd, 4); PUT(TCA_BPF_NAME, name, strlen(name) + 1); PUT(TCA_BPF_FLAGS, &direct, 4);
        o->rta_len = (uint16_t)(p - (char *)o);
    }
    q.n.nlmsg_len = (uint32_t)(p - (char *)&q);
    if (send(nl, &q, q.n.nlmsg_len, 0) < 0) return -errno;
    static char buf[1 << 15];
    for (;;) {
        ssize_t l = recv(nl, buf, sizeof buf, 0);
        if (l < 0) { if (errno == EINTR) continue; return -errno; }
        for (struct nlmsghdr *m = (struct nlmsghdr *)buf; NLMSG_OK(m, l); m = NLMSG_NEXT(m, l)) {
            if (m->nlmsg_seq != seq) continue;
            if (m->nlmsg_type == NLMSG_ERROR) return ((struct nlmsgerr *)NLMSG_DATA(m))->error;
            if (m->nlmsg_type == NLMSG_DONE) return found;
            if (m->nlmsg_type == RTM_NEWTFILTER && ours(m)) found = 1;
        }
    }
}
static uint32_t side(int out) { return TC_H_MAKE(TC_H_CLSACT, out ? TC_H_MIN_EGRESS : TC_H_MIN_INGRESS); }
static void tc_clear(int ifindex) {                     /* our filters, also those of an earlier run that was killed */
    for (int out = 0; out < 2; out++)
        if (tc_ask(RTM_GETTFILTER, NLM_F_DUMP, ifindex, side(out), 0, 0, NULL, -1, NULL) > 0)
            tc_ask(RTM_DELTFILTER, 0, ifindex, side(out), 0, IQ_PRIO | htons(ETH_P_ALL), NULL, -1, NULL);
}

static void tc_clear_all(void) {
    struct if_nameindex *ifs = if_nameindex();
    for (struct if_nameindex *i = ifs; i && i->if_index; i++) tc_clear((int)i->if_index);
    if (ifs) if_freenameindex(ifs);
}

/* The places a program is wanted at. An interface that goes (a radio restarting, a PPPoE session) and comes back is a
 * new one for the kernel, so the list is looked through once per window. */
enum { COUNT_UP, COUNT_DOWN, UP, DOWN, MARK_ONLY, WAN, NPROGS };
static const char *const PROGS[NPROGS] = { "tc_up_acct", "tc_down_acct", "tc_up", "tc_down", "tc_mark", "tc_wan" };
static int prog_fd[NPROGS] = { -1, -1, -1, -1, -1, -1 };
static int marks;                                       /* -M: apply the class decisions here as well */
static struct place { char dev[IF_NAMESIZE]; int out, prog, ifindex, link; uint32_t seen; } places[40];
static int nplaces, filters_only;                       /* -x: never use TCX links */

static void leave(struct place *p) {
    if (p->link >= 0) close(p->link);
    else if (p->ifindex) tc_clear(p->ifindex);
    p->link = -1; p->ifindex = 0;
}

static int attach(struct place *p, int ifindex) {
    leave(p);
    if (!filters_only) {
        union { union bpf_attr a; uint32_t w[4]; } q; memset(&q, 0, sizeof q);     /* prog_fd, ifindex, attach type, flags */
        q.w[0] = (uint32_t)prog_fd[p->prog]; q.w[1] = (uint32_t)ifindex; q.w[2] = p->out ? 47 : 46;   /* BPF_TCX_EGRESS, _INGRESS */
        p->link = (int)sys_bpf(BPF_LINK_CREATE, &q.a);
        if (p->link >= 0) { p->ifindex = ifindex; return 0; }
        if (errno == ENODEV) return -ENODEV;
        filters_only = 1;                                 /* before Linux 6.6 */
    }
    int r = tc_ask(RTM_NEWQDISC, NLM_F_CREATE | NLM_F_EXCL, ifindex, TC_H_CLSACT, TC_H_MAKE(TC_H_CLSACT, 0), 0, "clsact", -1, NULL);
    if (r && r != -EEXIST) return r;
    char name[32]; snprintf(name, sizeof name, IQ_NAME "%s", PROGS[p->prog]);
    r = tc_ask(RTM_NEWTFILTER, NLM_F_CREATE, ifindex, side(p->out), 1, IQ_PRIO | htons(ETH_P_ALL), "bpf", prog_fd[p->prog], name);
    if (!r) p->ifindex = ifindex;
    return r;
}

static uint32_t looks;
static int want(const char *dev, int out, int prog) {
    int ifindex = (int)if_nametoindex(dev);
    struct place *p = NULL;
    for (int i = 0; i < nplaces && !p; i++) if (places[i].out == out && !strcmp(places[i].dev, dev)) p = &places[i];
    if (!p) {
        for (int i = 0; i < nplaces && !p; i++) if (!places[i].seen) p = &places[i];
        if (!p) { if (nplaces >= 40) return -ENOSPC; p = &places[nplaces++]; }
        memset(p, 0, sizeof *p); snprintf(p->dev, sizeof p->dev, "%s", dev); p->out = out; p->prog = prog; p->link = -1;
    }
    p->seen = looks;
    return !ifindex ? -ENODEV : p->ifindex == ifindex ? 0 : attach(p, ifindex);
}

static int nports;
/* Attach whatever is not attached yet; the last error, 0 if everything is in place. */
static int keep_attached(void) {
    char path[128]; snprintf(path, sizeof path, "/sys/class/net/%s/brif", lan_if);
    int r, bad = 0; nports = 0; looks++;
    DIR *d = opendir(path);
    if (d) {                                              /* bridge: mark before its shaper, account on the ports */
        struct dirent *e;
        while ((e = readdir(d))) {
            if (e->d_name[0] == '.' || strlen(e->d_name) >= IF_NAMESIZE) continue;
            nports++;
            if ((r = want(e->d_name, 0, marks ? UP : COUNT_UP))) bad = r;
            if ((r = want(e->d_name, 1, COUNT_DOWN))) bad = r;
        }
        closedir(d);
        if (marks && (r = want(lan_if, 1, MARK_ONLY))) bad = r;
    } else {
        if ((r = want(lan_if, 0, marks ? UP : COUNT_UP))) bad = r;
        if ((r = want(lan_if, 1, marks ? DOWN : COUNT_DOWN))) bad = r;
    }
    if (marks && wan_if) want(wan_if, 1, WAN);           /* (a WAN that is down comes later) */
    for (int i = 0; i < nplaces; i++)
        if (places[i].seen && places[i].seen != looks) { leave(&places[i]); places[i].seen = 0; places[i].dev[0] = 0; }
    return bad;
}

static void kernel_detach(void) {
    for (int i = 0; i < nplaces; i++) leave(&places[i]);
    nplaces = 0;
}

static int kernel_write_cfg(void) { uint32_t z = 0; return bpf_elem(BPF_MAP_UPDATE_ELEM, fd_cfg, &z, &kcfg, BPF_ANY); }

static int set_net(int i4, int i6) {
    for (int i = 0; i < nnets; i++) {
        uint8_t m[16] = {0};
        for (int b = 0; b < nets[i].plen; b++) m[b / 8] |= (uint8_t)(0x80 >> (b % 8));
        if (nets[i].fam == 4 && i4 < 4) {
            uint32_t a4, m4; memcpy(&a4, nets[i].addr, 4); memcpy(&m4, m, 4);
            kcfg.net4[i4][0] = a4 & m4; kcfg.net4[i4][1] = m4; i4++;
        } else if (nets[i].fam == 6 && i6 < 4) {
            uint8_t a[16]; for (int j = 0; j < 16; j++) a[j] = nets[i].addr[j] & m[j];
            memcpy(&kcfg.net6[i6][0], a, 8); memcpy(&kcfg.net6[i6][1], a + 8, 8);
            memcpy(&kcfg.net6[i6][2], m, 8); memcpy(&kcfg.net6[i6][3], m + 8, 8); i6++;
        }
    }
    kcfg.n4 = (uint32_t)i4; kcfg.n6 = (uint32_t)i6;
    return 0;
}

static void wan_kind(void) {                            /* PPPoE and WireGuard have no Ethernet header */
    if (!wan_if) return;
    char path[96]; snprintf(path, sizeof path, "/sys/class/net/%s/type", wan_if);
    FILE *f = fopen(path, "r"); int type = 1; if (!f) return;
    if (fscanf(f, "%d", &type) == 1) kcfg.wan_l2 = type == 1;          /* ARPHRD_ETHER */
    fclose(f);
}

static int kernel_attach(void) {
    struct rlimit all = { RLIM_INFINITY, RLIM_INFINITY }; setrlimit(RLIMIT_MEMLOCK, &all);     /* before Linux 5.11 */
    if (elf_open(bpf_obj)) return -1;
    tc_clear_all();                                       /* what a killed run left on an older kernel */
    char path[128]; snprintf(path, sizeof path, "/sys/class/net/%s/brif", lan_if);
    int bridge = access(path, F_OK) == 0;
    for (int i = 0; i < NPROGS; i++) {
        if (i >= UP && !marks) break;
        if (marks && (i == COUNT_UP || (bridge ? i == DOWN : i == MARK_ONLY || i == COUNT_DOWN))) continue;
        if (i == WAN && !wan_if) continue;
        if ((prog_fd[i] = prog_load(PROGS[i])) < 0) return -1;
    }
    munmap(elf, elf_len);
    fd_flows = map_fd("iq_flows"); fd_verdict = map_fd("iq_verdict"); fd_cfg = map_fd("iq_cfg"); fd_stats = map_fd("iq_stats");
    if (fd_flows < 0 || fd_verdict < 0 || fd_cfg < 0 || fd_stats < 0) { perror("maps"); return -1; }
    FILE *pf = fopen("/sys/devices/system/cpu/possible", "r");
    if (pf) { int a = 0, b = 0; char sep = 0; int n = fscanf(pf, "%d%c%d", &a, &sep, &b); ncpu = n == 3 && sep == '-' ? b + 1 : a + 1; fclose(pf); }
    memset(&kcfg, 0, sizeof kcfg);
    set_net(0, 0);
    for (int t = 0; t < 8; t++) kcfg.dscp[t] = 255;
    kcfg.wan_l2 = 1; wan_kind();
    if (kernel_write_cfg()) { perror("write iq_cfg"); return -1; }
    int r = keep_attached();
    if (r) { fprintf(stderr, "could not attach to %s: %s\n", lan_if, strerror(-r)); kernel_detach(); return -1; }
    fprintf(stderr, "kernel flow engine on %s%s%s, %s\n", lan_if, nports ? " (bridge ports: accounting after the shaper)" :
            " (single interface: LAN round trips include this interface's queue)", marks ? " + marks" : "",
            filters_only ? "clsact filters" : "TCX links");
    return 0;
}

static void kernel_roll(FILE *o, double now) {
    keep_attached(); wan_kind();
    kcfg.gen++;                                         /* new packets go to the other half from now on */
    kernel_write_cfg();
    struct timespec pause = { 0, 2000000 }; nanosleep(&pause, NULL);   /* let in-flight programs finish */
    uint32_t old = kcfg.gen - 1;
    rolls++;
    static struct iq_key dead[IQ_MAX_FLOWS];
    int ndead = 0;
    struct iq_key cur, next; int first = 1;
    char la[INET6_ADDRSTRLEN], ra[INET6_ADDRSTRLEN];
    static struct iq_val v;
    while (bpf_next(fd_flows, first ? NULL : &cur, &next) == 0) {
        first = 0; cur = next;
        if (bpf_elem(BPF_MAP_LOOKUP_ELEM, fd_flows, &cur, &v, 0)) continue;
        struct key k; memcpy(&k, &cur, sizeof k);
        struct flow *f = lookup(&k, now);
        if (!f) continue;
        f->seen = rolls;
        f->first = v.first / 1e9; f->last = v.last / 1e9;
        f->pk_up = v.pk_up; f->pk_dn = v.pk_dn; f->by_up = v.by_up; f->by_dn = v.by_dn;
        f->syn = v.syn; f->fin = v.fin;
        f->early_n = v.early_n > EARLY_N ? EARLY_N : v.early_n;
        for (int j = 0; j < f->early_n; j++) { f->e_t[j] = v.e_t[j] / 1e6f; f->e_size[j] = v.e_size[j]; f->e_dir[j] = v.e_dir[j]; }
        struct iq_half *h = &v.w[old & 1];
        struct win *w = &f->w;
        memset(w, 0, sizeof *w); w->dscp_up = 255;
        if (h->gen == old) {
            w->pk_up = h->pk_up; w->by_up = h->by_up; w->sq_up = h->sq_up; w->mx_up = h->mx_up;
            w->pk_dn = h->pk_dn; w->by_dn = h->by_dn; w->sq_dn = h->sq_dn; w->mx_dn = h->mx_dn;
            w->small = h->small; w->large = h->large;
            w->iat_n_up = h->iat_n_up; w->iat_s_up = h->iat_s_up / 1e6; w->iat_q_up = h->iat_q_up / 1e12;
            w->iat_n_dn = h->iat_n_dn; w->iat_s_dn = h->iat_s_dn / 1e6; w->iat_q_dn = h->iat_q_dn / 1e12;
            w->ect0 = h->ect0; w->ect1 = h->ect1; w->ce = h->ce; w->dscp_up = h->dscp_up;
            w->retx_up = h->retx_up; w->retx_dn = h->retx_dn; w->fr_up = h->fr_up; w->fr_dn = h->fr_dn;
            w->rw_n = h->rw_n; w->rw_s = h->rw_s / 1e3; w->rw_min = h->rw_min / 1e3; w->rw_max = h->rw_max / 1e3;
            w->rl_n = h->rl_n; w->rl_s = h->rl_s / 1e3; w->rl_min = h->rl_min / 1e3; w->rl_max = h->rl_max / 1e3;
            w->sp_n = h->sp_n; w->sp_s = h->sp_s / 1e3;
        }
        addr_str(f->k.fam, f->k.lan, la); addr_str(f->k.fam, f->k.rem, ra);
        emit_flow(o, f, la, ra);
        double idle = now - f->last;
        if (idle > idle_timeout || (f->fin && idle > 3.0)) {
            fprintf(o, "X %u %s %s %u %u %u\n", f->k.fam, la, ra, f->k.proto, f->k.lport, f->k.rport);
            f->used = 2; nflows--; ntomb++;
            if (ndead < IQ_MAX_FLOWS) dead[ndead++] = cur;
        }
    }
    for (int i = 0; i < ndead; i++) {                   /* delete after the walk: deleting resets the iteration */
        bpf_elem(BPF_MAP_DELETE_ELEM, fd_flows, &dead[i], NULL, 0);
        bpf_elem(BPF_MAP_DELETE_ELEM, fd_verdict, &dead[i], NULL, 0);
    }
    for (int i = 0; i < TABLE_SIZE; i++) {             /* evicted by the kernel's LRU: tell the engine */
        struct flow *f = &tab[i];
        if (f->used != 1 || f->seen == rolls) continue;
        addr_str(f->k.fam, f->k.lan, la); addr_str(f->k.fam, f->k.rem, ra);
        fprintf(o, "X %u %s %s %u %u %u\n", f->k.fam, la, ra, f->k.proto, f->k.lport, f->k.rport);
        f->used = 2; nflows--; ntomb++;
    }
    if (ntomb > TABLE_SIZE / 4) rebuild();
    uint32_t z = 0;
    static struct iq_stats pst[512];                    /* per-CPU array: one value per possible CPU */
    if (ncpu > 0 && ncpu <= 512 && bpf_elem(BPF_MAP_LOOKUP_ELEM, fd_stats, &z, pst, 0) == 0) {
        packets = bytes_total = kdrop = 0;
        for (int c = 0; c < ncpu; c++) { packets += pst[c].packets; bytes_total += pst[c].bytes; kdrop += pst[c].insert_failed; }
        kpk = packets;
    }
    fprintf(o, "E %llu %llu %llu %llu %d %llu\n", (unsigned long long)packets, (unsigned long long)bytes_total,
            (unsigned long long)kpk, (unsigned long long)kdrop, nflows, (unsigned long long)overflow);
    fflush(o);
}

static void kernel_command(const char *line) {
    if (line[0] == 'M') {
        unsigned fam, proto, lp, rp, tin; char la[64], ra[64];
        if (sscanf(line + 1, "%u %63s %63s %u %u %u %u", &fam, la, ra, &proto, &lp, &rp, &tin) != 7) return;
        struct iq_key k; memset(&k, 0, sizeof k);
        k.fam = (uint8_t)fam; k.proto = (uint8_t)proto; k.lport = (uint16_t)lp; k.rport = (uint16_t)rp;
        int af = fam == 4 ? AF_INET : AF_INET6;
        if (inet_pton(af, la, k.lan) != 1 || inet_pton(af, ra, k.rem) != 1) return;
        if (tin >= IQ_TINS) bpf_elem(BPF_MAP_DELETE_ELEM, fd_verdict, &k, NULL, 0);
        else { uint32_t t = tin; bpf_elem(BPF_MAP_UPDATE_ELEM, fd_verdict, &k, &t, BPF_ANY); }
    } else if (line[0] == 'C') {                        /* clear every verdict (engine paused or bypassed) */
        struct iq_key k, n;
        while (bpf_next(fd_verdict, NULL, &n) == 0) { k = n; if (bpf_elem(BPF_MAP_DELETE_ELEM, fd_verdict, &k, NULL, 0)) break; }
    } else if (line[0] == 'P') {
        /* "P <rewrite DSCP> <priority> <dscp> ...", one pair per class; classes that are not named keep no priority */
        unsigned v[1 + 2 * IQ_TINS] = { 0 }; int n = 0; char *end; const char *p = line + 1;
        while (n < 1 + 2 * IQ_TINS) { unsigned long x = strtoul(p, &end, 10); if (end == p) break; v[n++] = (unsigned)x; p = end; }
        if (n < 3 || n % 2 == 0) return;
        kcfg.mark_dscp = v[0];
        for (int t = 0; t < IQ_TINS; t++) {
            int given = 2 + 2 * t < n;
            kcfg.prio[t] = given ? v[1 + 2 * t] : 0;
            kcfg.dscp[t] = (uint8_t)(given && v[2 + 2 * t] <= 63 ? v[2 + 2 * t] : 255);
        }
        kernel_write_cfg();
    }
}

/* Whole lines from the engine, as many as have arrived. (Not with stdio: poll() cannot see what stdio has already
 * read, so of two requests arriving together the second one waited for ever, and the engine with it.) */
static int read_lines(void (*done)(const char *)) {
    static char buf[1 << 14]; static size_t len;
    ssize_t n = read(0, buf + len, sizeof buf - 1 - len);
    if (n <= 0) return n < 0 && errno == EINTR ? 0 : -1;       /* -1: the engine is gone */
    len += (size_t)n; buf[len] = 0;
    char *p = buf, *e;
    while (!stop && (e = strchr(p, '\n'))) { *e = 0; done(p); p = e + 1; }
    len -= (size_t)(p - buf); memmove(buf, p, len);
    if (len >= sizeof buf - 1) len = 0;                        /* no line of ours is that long */
    return 0;
}

static void kernel_line(const char *line) {
    if (line[0] == 'R') kernel_roll(stdout, mono());
    else if (line[0] == 'M' || line[0] == 'P' || line[0] == 'C') kernel_command(line);
    else if (line[0] == 'Q') stop = 1;
}

static int kernel_main(void) {
    if (kernel_attach()) return 3;
    struct pollfd pf = { .fd = 0, .events = POLLIN };
    while (!stop) {
        int r = poll(&pf, 1, 200);
        if (r < 0) { if (errno == EINTR) continue; break; }
        if (r == 0) continue;
        if (pf.revents & (POLLHUP | POLLERR) && !(pf.revents & POLLIN)) break;
        if (read_lines(kernel_line)) break;
    }
    kernel_detach();
    return 0;
}

static void on_sig(int s) { (void)s; stop = 1; }

/* ------------------------------------------------------------------ delay probes (-P) */
#define REFL_MAX 16
#define PEND 4096
#ifndef SO_TIMESTAMPNS
#define SO_TIMESTAMPNS 35
#endif
static struct refl {
    int v6, echo; struct sockaddr_storage to; socklen_t len;
    unsigned long sent, recv, ts_ok; double normal[3]; int known[3];   /* up, down, round trip */
    unsigned miss; double ts_t, ts_next, echo_next;                    /* asked for timestamps since the last one came; when that was; next tries */
    char how;                                                          /* its last answer: 't', 'e', '6', 'd' or 'c' */
} refl[REFL_MAX];
static struct { int used, r, type; double tx; } pend[PEND];
static int nrefl, s4 = -1, s6 = -1, alarm_fd = -1, high; static uint16_t ident, pseq;
static double pace_s = 0.1, surge_ms = 1e9, next_round;

static double day_ms(double wall) { double s = wall - 86400.0 * (double)(long long)(wall / 86400.0); return s * 1000.0; }
static double wrap_ms(double d) { while (d > 43200000.0) d -= 86400000.0; while (d < -43200000.0) d += 86400000.0; return d; }

static void probe_send(struct refl *f, int r, int type) {
    int fd = f->v6 ? s6 : s4; if (fd < 0) return;
    uint8_t p[32]; memset(p, 0, sizeof p); size_t n;
    pseq++;
    double tx = realt();
    p[0] = (uint8_t)type; p[4] = ident >> 8; p[5] = ident & 255; p[6] = pseq >> 8; p[7] = pseq & 255;
    if (type == 13) { uint32_t ms = htonl((uint32_t)day_ms(tx)); memcpy(p + 8, &ms, 4); n = 20; }
    else { memcpy(p + 8, "IntentQoS delay probe..", 24); n = 32; }
    if (!f->v6) {                                                          /* (the kernel adds the checksum of ICMPv6) */
        uint32_t s = 0; for (size_t i = 0; i < n; i += 2) s += (uint32_t)p[i] << 8 | p[i + 1];
        s = (s >> 16) + (s & 0xffff); s += s >> 16; s = ~s & 0xffff; p[2] = s >> 8; p[3] = s & 255;
    }
    pend[pseq % PEND].used = 1 + pseq; pend[pseq % PEND].r = r; pend[pseq % PEND].type = type; pend[pseq % PEND].tx = tx;
    if (sendto(fd, p, n, MSG_DONTWAIT, (struct sockaddr *)&f->to, f->len) >= 0) f->sent++;
}

/* Not every network lets timestamps through, and the one the router is moved to next may not. Who has given none for half a second is
   asked for an echo as well, and for a timestamp every five seconds. While somebody gives them, the others are asked once a second, and
   one that is alone in it twice as often as the engine says: a round trip cannot tell which direction is the slow one. */
static int gives_ts(const struct refl *f, double t) { return !f->v6 && !f->echo && (f->miss < 3 || t - f->ts_t < 0.5); }

/* Some networks let no ping through at all: a company's guest Wi-Fi, a hostel. When nobody has answered one on this line within a second and a
   half, the same addresses are asked for a name as well (DNS), and where that brings nothing either, for a connection (TCP, port 443) that is
   dropped as soon as it stands. Each answer tells a round trip, as an echo does. A ping is tried every five seconds, and once one is answered
   only pings count: silence is an outage then, or a queue. (The box of some providers goes on answering names when its line is cut.)
   (OWN_MARK: the router's own probes do not wait in the home's queues, see enforce.py.) */
#define DNS_PORT 53
#define WEB_PORT 443
#define OWN_MARK 0x490051u
#define CONNS 32
#define CONN_S 0.95                                                        /* (after a second the kernel asks again: then an answer says nothing) */
static int d4 = -1, d6 = -1; static unsigned turn;
static int pinged; static double line_t, dns_t, dns_from;                  /* a ping was answered on this line, which we know since; the last name; asking for them since */
static struct { int fd, r; double tx; } conn[CONNS];

static double quiet(void) { return 3.5 * pace_s > 1.5 ? 3.5 * pace_s : 1.5; }          /* silence for so long means something */

static void own(int fd) { uint32_t m = OWN_MARK; setsockopt(fd, SOL_SOCKET, SO_MARK, &m, sizeof m); }

static struct sockaddr_storage at_port(const struct refl *f, uint16_t port) {
    struct sockaddr_storage a = f->to; ((struct sockaddr_in *)&a)->sin_port = htons(port); return a;      /* (at the same place for IPv6) */
}

static void dns_ask(int r) {
    static const uint8_t what[] = { 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 9, 'l', 'o', 'c', 'a', 'l', 'h', 'o', 's', 't', 0, 0, 1, 0, 1 };
    struct refl *f = &refl[r]; int *fd = f->v6 ? &d6 : &d4, on = 1;        /* (every server knows that name by itself) */
    if (*fd < 0) {
        if ((*fd = socket(f->v6 ? AF_INET6 : AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0)) < 0) return;
        setsockopt(*fd, SOL_SOCKET, SO_TIMESTAMPNS, &on, sizeof on); own(*fd);
    }
    uint8_t p[2 + sizeof what]; memcpy(p + 2, what, sizeof what); pseq++; p[0] = pseq >> 8; p[1] = pseq & 255;
    struct sockaddr_storage to = at_port(f, DNS_PORT); unsigned k = pseq % PEND;
    pend[k].used = 1 + pseq; pend[k].r = r; pend[k].type = DNS_PORT; pend[k].tx = realt();
    if (sendto(*fd, p, sizeof p, MSG_DONTWAIT, (struct sockaddr *)&to, f->len) >= 0) f->sent++;
}

static int conn_ask(int r) {
    struct refl *f = &refl[r]; int i = 0; struct linger drop = { 1, 0 }; struct sockaddr_storage to = at_port(f, WEB_PORT);
    while (i < CONNS && conn[i].fd >= 0) i++;
    int fd = i == CONNS ? -1 : socket(to.ss_family, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0); if (fd < 0) return 0;
    setsockopt(fd, SOL_SOCKET, SO_LINGER, &drop, sizeof drop); own(fd);
    conn[i].tx = realt(); conn[i].r = r;
    if (connect(fd, (struct sockaddr *)&to, f->len) && errno != EINPROGRESS) { close(fd); return 0; }
    conn[i].fd = fd; f->sent++; return 1;
}

static void probe_elsewhere(double t) {                                    /* no ping is answered here */
    turn++;
    if (dns_from == 0) dns_from = t;
    for (int r = 0; r < nrefl; r++) if ((r + turn) % 2 == 0) dns_ask(r);
    if (t - (dns_t > dns_from ? dns_t : dns_from) <= quiet()) return;
    int want = pace_s >= 0.5 ? 2 : 1;                                      /* (in a quiet hour two, so that one lost packet is no silence) */
    for (unsigned k = 0; k < (unsigned)nrefl && want; k++) want -= conn_ask((int)((turn + k) % (unsigned)nrefl));
}

static double probe_round(double t) {                                      /* returns the time until the next one */
    int apart = 0, deaf = !pinged && t - line_t > quiet();
    if (deaf) probe_elsewhere(t); else dns_from = 0;
    for (int r = 0; r < nrefl; r++) apart += refl[r].ts_ok && gives_ts(&refl[r], t);
    for (int r = 0; r < nrefl; r++) {
        struct refl *f = &refl[r]; int ok = gives_ts(f, t);
        if (!f->v6 && !f->echo && (ok || t >= f->ts_next)) {
            probe_send(f, r, 13); f->miss++;
            if (!ok && f->miss >= 13) f->ts_next = t + 5.0;
        }
        if (!ok && (!(apart || deaf) || t >= f->echo_next)) { probe_send(f, r, f->v6 ? ICMP6_ECHO_REQUEST : 8); f->echo_next = t + (deaf ? 4.95 : 0.95); }
    }
    return apart == 1 && nrefl > 1 ? 0.5 * pace_s : pace_s;
}

static void probe_forget(void) {                                           /* another line: nothing is known of it */
    line_t = mono(); pinged = 0; dns_t = dns_from = 0;
    for (int r = 0; r < nrefl; r++) { memset(refl[r].known, 0, sizeof refl[r].known); refl[r].miss = 3; refl[r].ts_t = refl[r].ts_next = refl[r].echo_next = 0; }
}

static ssize_t take(int fd, uint8_t *b, size_t size, double *rx) {         /* one packet, and when the kernel had it */
    uint8_t c[128]; struct iovec io = { b, size }; struct msghdr m; memset(&m, 0, sizeof m);
    m.msg_iov = &io; m.msg_iovlen = 1; m.msg_control = c; m.msg_controllen = sizeof c;
    ssize_t n = recvmsg(fd, &m, MSG_DONTWAIT); *rx = realt();
    if (n > 0) for (struct cmsghdr *h = CMSG_FIRSTHDR(&m); h; h = CMSG_NXTHDR(&m, h))
        if (h->cmsg_level == SOL_SOCKET && h->cmsg_type == SO_TIMESTAMPNS) {
            if (h->cmsg_len >= CMSG_LEN(16)) { int64_t t[2]; memcpy(t, CMSG_DATA(h), 16); *rx = (double)t[0] + (double)t[1] / 1e9; }
            else if (h->cmsg_len >= CMSG_LEN(8)) { int32_t t[2]; memcpy(t, CMSG_DATA(h), 8); *rx = (double)t[0] + (double)t[1] / 1e9; }
        }
    return n;
}

static void tell(int r, char how, double rtt, double up, double down) {
    struct refl *f = &refl[r]; double over = -1e9;
    f->recv++; f->how = how;
    if (how == 't') {
        printf("s %.4f %d %.3f %.3f %.3f\n", mono(), r, rtt, up, down);
        if (f->known[0] && up - f->normal[0] > over) over = up - f->normal[0];
        if (f->known[1] && down - f->normal[1] > over) over = down - f->normal[1];
    } else {
        printf("s %.4f %d %.3f - -\n", mono(), r, rtt);
        if (f->known[2]) over = rtt - f->normal[2];
    }
    high = over > surge_ms ? high + 1 : 0;
    if (high == 2 && alarm_fd >= 0) { ssize_t w = write(alarm_fd, "!", 1); (void)w; }
}

static void dns_recv(int fd) {
    uint8_t b[600]; double rx; ssize_t n;
    while ((n = take(fd, b, sizeof b, &rx)) > 0) {
        unsigned seq = n < 12 ? 0 : (unsigned)(b[0] << 8 | b[1]), k = seq % PEND;
        if (n < 12 || !(b[2] & 0x80) || pend[k].type != DNS_PORT || pend[k].used != (int)(1 + seq)) continue;
        pend[k].used = 0; dns_t = mono();
        tell(pend[k].r, 'd', (rx - pend[k].tx) * 1000.0, 0, 0);
    }
}

static void conn_look(int i, int done) {                                   /* it stands or was refused; or nobody has answered in time */
    int e = 0; socklen_t l = sizeof e; double rtt = (realt() - conn[i].tx) * 1000.0;
    struct tcp_info ti; socklen_t k = sizeof ti; memset(&ti, 0, sizeof ti);
    if (done && getsockopt(conn[i].fd, SOL_SOCKET, SO_ERROR, &e, &l) == 0 && (e == 0 || e == ECONNREFUSED) && rtt < CONN_S * 1000) {
        if (!e && getsockopt(conn[i].fd, IPPROTO_TCP, TCP_INFO, &ti, &k) == 0 && ti.tcpi_rtt) rtt = ti.tcpi_rtt / 1000.0;
        tell(conn[i].r, 'c', rtt, 0, 0);
    }
    close(conn[i].fd); conn[i].fd = -1;
}

static void probe_recv(int fd, int v6) {
    uint8_t b[1500]; double rx; ssize_t n;
    while ((n = take(fd, b, sizeof b, &rx)) > 0) {
        uint8_t *q = b;
        if (!v6) { if (n < 28) continue; size_t hl = (size_t)(b[0] & 15) * 4; q += hl; n -= (ssize_t)hl; }
        if (n < 8 || (q[4] << 8 | q[5]) != ident || (v6 ? q[0] != ICMP6_ECHO_REPLY : q[0] != 0 && q[0] != 14)) continue;
        unsigned seq = (unsigned)(q[6] << 8 | q[7]), k = seq % PEND;
        if (pend[k].used != (int)(1 + seq) || pend[k].type == DNS_PORT) continue;
        pend[k].used = 0; pinged = 1;
        struct refl *f = &refl[pend[k].r];
        double up = 0, down = 0; char how = v6 ? '6' : 'e';
        if (q[0] == 14 && n >= 20) {
            uint32_t t[3]; memcpy(t, q + 8, 12); for (int i = 0; i < 3; i++) t[i] = ntohl(t[i]);
            if (!((t[1] | t[2]) & 0x80000000u)) {                          /* the high bit marks a clock that is no time of day */
                how = 't'; f->ts_ok++; f->miss = 0; f->ts_t = mono();
                up = wrap_ms((double)t[1] - (double)t[0]); down = wrap_ms(day_ms(rx) - (double)t[2]);
            }
        }
        tell(pend[k].r, how, (rx - pend[k].tx) * 1000.0, up, down);
    }
}

/* ------------------------------------------------------------------ how fast does it come? (-W) */
#define LOOKS 32
#define SPAN 0.080
#define STILL_MS 40.0
static struct { int fd; unsigned n; double t[LOOKS], next, said, most, held, now, usual, moved, still; uint64_t b[LOOKS]; } meter = { .fd = -1 };

static void meter_open(const char *dev) {
    char p[96];
    if (meter.fd >= 0) close(meter.fd);
    memset(&meter, 0, sizeof meter); meter.fd = -1;
    if (!*dev || strchr(dev, '/') || strlen(dev) >= IF_NAMESIZE) return;
    snprintf(p, sizeof p, "/sys/class/net/%s/statistics/rx_bytes", dev);
    meter.fd = open(p, O_RDONLY | O_CLOEXEC);
}

static int meter_at(double t) {                                            /* the latest look that is not younger than t */
    for (unsigned k = 1; k <= LOOKS && k <= meter.n; k++) if (meter.t[(meter.n - k) % LOOKS] <= t + 1e-4) return (int)((meter.n - k) % LOOKS);
    return -1;
}

static double meter_rate(int a, int b) {
    double dt = meter.t[b] - meter.t[a];
    return dt < 0.5 * SPAN || dt > 2 * SPAN || meter.b[b] < meter.b[a] ? 0 : (double)(meter.b[b] - meter.b[a]) * 0.008 / dt;
}

static void meter_look(double t) {
    char s[32]; ssize_t k = pread(meter.fd, s, sizeof s - 1, 0);
    meter.next = t + 0.010;
    if (k <= 0) { close(meter.fd); meter.fd = -1; return; }                /* the interface is gone */
    s[k] = 0;
    int c = (int)(meter.n % LOOKS); meter.t[c] = t; meter.b[c] = strtoull(s, NULL, 10); meter.n++;
    int b = meter_at(t - SPAN), a = meter_at(t - 2 * SPAN);
    meter.now = b < 0 ? 0 : meter_rate(b, c);
    double before = a < 0 || b < 0 ? 0 : meter_rate(a, b), both = before < meter.now ? before : meter.now;
    if (meter.now > meter.most) meter.most = meter.now;
    if (both > meter.held) meter.held = both;
    /* does it move? In this hundredth of a second a sixth of what usually comes in one, or more */
    int l = (int)((meter.n - 2) % LOOKS), again = 0;
    double last = meter.n > 1 && t > meter.t[l] ? (double)(meter.b[c] - meter.b[l]) * 0.008 / (t - meter.t[l]) : 0;
    double still = meter.usual >= 100 && meter.moved > 0 ? ((last * 6 >= meter.usual ? meter.t[l] : t) - meter.moved) * 1000 : 0;
    if (still > meter.still) meter.still = still;
    if (last * 6 >= meter.usual) {
        again = still >= STILL_MS;
        meter.moved = t;
        meter.usual = meter.now > 0.9 * meter.usual ? meter.now : 0.9 * meter.usual;
    }
    if (again || t - meter.said >= 0.1) {
        if (meter.most >= 1000 || again) { printf("b %.3f %.0f %.0f %.0f %.0f\n", t, meter.most, meter.held, meter.now, meter.still); meter.still = 0; }
        meter.said = t; meter.most = meter.held = 0;
    }
}

static void probe_line(const char *l) {
    double v; int r; char k, dev[32];
    if (l[0] == 'I' && sscanf(l + 1, "%lf", &v) == 1 && v >= 5) {
        double t = mono(); pace_s = v / 1000.0;
        if (next_round > t + pace_s) next_round = t;                       /* sooner than planned: now */
    } else if (l[0] == 'S' && sscanf(l + 1, "%lf", &v) == 1) surge_ms = v;
    else if (l[0] == 'N' && sscanf(l + 1, "%d %c %lf", &r, &k, &v) == 3 && r >= 0 && r < nrefl) {
        int i = k == 'u' ? 0 : k == 'd' ? 1 : 2; refl[r].normal[i] = v; refl[r].known[i] = 1;
    } else if (l[0] == 'W') meter_open(sscanf(l + 1, "%31s", dev) == 1 ? dev : "");
    else if (l[0] == 'F') probe_forget();
    else if (l[0] == 'Q') stop = 1;
}

static int probe_main(char **who, int n, int echo) {
    int on = 1;
    for (int i = 0; i < n && nrefl < REFL_MAX; i++) {
        struct refl *f = &refl[nrefl++]; memset(f, 0, sizeof *f);
        struct sockaddr_in *a = (struct sockaddr_in *)&f->to; struct sockaddr_in6 *b = (struct sockaddr_in6 *)&f->to;
        f->echo = echo; f->how = strchr(who[i], ':') ? '6' : 'e';
        if (inet_pton(AF_INET, who[i], &a->sin_addr) == 1) { a->sin_family = AF_INET; f->len = sizeof *a; }
        else if (inet_pton(AF_INET6, who[i], &b->sin6_addr) == 1) { b->sin6_family = AF_INET6; f->len = sizeof *b; f->v6 = 1; }
        else { fprintf(stderr, "not an address: %s\n", who[i]); return 2; }
        if (f->v6 && s6 < 0) s6 = -2; else if (!f->v6 && s4 < 0) s4 = -2;  /* wanted */
    }
    if (s4 == -2 && (s4 = socket(AF_INET, SOCK_RAW | SOCK_CLOEXEC, IPPROTO_ICMP)) >= 0) {
        uint32_t want = ~((1u << 0) | (1u << 14)); setsockopt(s4, 255 /* SOL_RAW */, 1 /* ICMP_FILTER */, &want, sizeof want);
        setsockopt(s4, SOL_SOCKET, SO_TIMESTAMPNS, &on, sizeof on);
    }
    if (s6 == -2 && (s6 = socket(AF_INET6, SOCK_RAW | SOCK_CLOEXEC, IPPROTO_ICMPV6)) >= 0) {
        struct icmp6_filter want; ICMP6_FILTER_SETBLOCKALL(&want); ICMP6_FILTER_SETPASS(ICMP6_ECHO_REPLY, &want);
        setsockopt(s6, IPPROTO_ICMPV6, ICMP6_FILTER, &want, sizeof want);
        setsockopt(s6, SOL_SOCKET, SO_TIMESTAMPNS, &on, sizeof on);
    }
    if (s4 < 0 && s6 < 0) { perror("raw socket"); return 1; }
    if (alarm_fd >= 0) fcntl(alarm_fd, F_SETFL, O_NONBLOCK);
    static char out[1 << 15]; setvbuf(stdout, out, _IOFBF, sizeof out);
    fcntl(1, F_SETFL, O_NONBLOCK);                                         /* an engine that does not read must not stop the probes */
    ident = (uint16_t)(getpid() ^ (getpid() >> 16) ^ 0x4951);
    printf("ok %d %d\n", s4 >= 0, s6 >= 0); fflush(stdout);
    for (int i = 0; i < CONNS; i++) conn[i].fd = -1;
    double told = mono(); next_round = told; probe_forget();
    while (!stop) {
        double t = mono();
        if (t >= next_round) {
            double w = probe_round(t);
            next_round = next_round + w > t ? next_round + w : t + w;
            continue;                                                      /* (sending took a moment) */
        }
        if (t - told >= 1.0) {
            told = t;
            for (int r = 0; r < nrefl; r++)
                printf("i %d %c %lu %lu\n", r, refl[r].how == 't' && !gives_ts(&refl[r], t) ? 'e' : refl[r].how, refl[r].sent, refl[r].recv);
        }
        int metering = meter.fd >= 0 && pace_s <= 0.25;
        if (metering && t >= meter.next) meter_look(t);
        if (fflush(stdout)) clearerr(stdout);
        struct pollfd pf[5 + CONNS] = { { .fd = 0, .events = POLLIN }, { .fd = s4, .events = POLLIN }, { .fd = s6, .events = POLLIN },
                                        { .fd = d4, .events = POLLIN }, { .fd = d6, .events = POLLIN } };
        int n = 5, which[CONNS];
        for (int i = 0; i < CONNS; i++) if (conn[i].fd >= 0) {
            if (realt() - conn[i].tx > CONN_S) conn_look(i, 0);
            else { pf[n].fd = conn[i].fd; pf[n].events = POLLOUT; which[n++ - 5] = i; }
        }
        double w = (metering && meter.fd >= 0 && meter.next < next_round ? meter.next : next_round) - t; int ms = (int)(w * 1000.0) + (w > 0);
        int k = poll(pf, (nfds_t)n, ms > 1000 ? 1000 : ms);
        if (k < 0) { if (errno == EINTR) continue; break; }
        if (pf[1].revents) probe_recv(s4, 0);
        if (pf[2].revents) probe_recv(s6, 1);
        if (pf[3].revents) dns_recv(d4);
        if (pf[4].revents) dns_recv(d6);
        for (int i = 5; i < n; i++) if (pf[i].revents) conn_look(which[i - 5], 1);
        if (pf[0].revents & POLLIN) { if (read_lines(probe_line)) break; }
        else if (pf[0].revents) break;                                     /* the engine is gone */
    }
    return 0;
}

static int ring_fd;
static void ring_line(const char *line) {
    if (line[0] == 'R') {
        struct tpacket_stats_v3 st; socklen_t l = sizeof st;
        if (getsockopt(ring_fd, SOL_PACKET, PACKET_STATISTICS, &st, &l) == 0) { kpk += st.tp_packets; kdrop += st.tp_drops; }
        roll(stdout, mono());
    } else if (line[0] == 'Q') stop = 1;
}

int main(int argc, char **argv) {
    const char *iface = NULL; int opt, probes = 0, echo = 0;
    while ((opt = getopt(argc, argv, "i:n:t:e:w:MxCPm:I:A:W:")) != -1) {
        if (opt == 'i') iface = optarg;
        else if (opt == 'P') probes = 1;
        else if (opt == 'm') echo = !strcmp(optarg, "echo");
        else if (opt == 'I') pace_s = atof(optarg) / 1000.0;
        else if (opt == 'A') alarm_fd = atoi(optarg);
        else if (opt == 'W') meter_open(optarg);
        else if (opt == 'e') bpf_obj = optarg;
        else if (opt == 'w') wan_if = optarg;
        else if (opt == 'M') marks = 1;
        else if (opt == 'x') filters_only = 1;
        else if (opt == 'C') { tc_clear_all(); return 0; }
        else if (opt == 'n') { if (nnets >= 32 || parse_net(optarg, &nets[nnets]) < 0) { fprintf(stderr, "bad subnet %s\n", optarg); return 2; } nnets++; }
        else if (opt == 't') idle_timeout = atof(optarg);
        else { fprintf(stderr, "usage: %s -i IFACE -n SUBNET [-n SUBNET...] [-t IDLE_S] [-e BPF_OBJ [-M -w WAN] [-x]]\n", argv[0]); return 2; }
    }
    if (probes) {
        signal(SIGTERM, on_sig); signal(SIGINT, on_sig); signal(SIGPIPE, SIG_IGN);
        if (pace_s < 0.005 || optind >= argc) { fprintf(stderr, "usage: %s -P [-m ts|echo] [-I MS] [-A FD] [-W DEV] ADDRESS...\n", argv[0]); return 2; }
        return probe_main(argv + optind, argc - optind, echo);
    }
    if (!iface || !nnets) { fprintf(stderr, "usage: %s -i IFACE -n SUBNET [-n SUBNET...]\n", argv[0]); return 2; }
    signal(SIGTERM, on_sig); signal(SIGINT, on_sig); signal(SIGPIPE, on_sig);
    tab = calloc(TABLE_SIZE, sizeof *tab);
    if (!tab) { perror("calloc"); return 1; }
    if (bpf_obj) { lan_if = iface; return kernel_main(); }

    int fd = socket(AF_PACKET, SOCK_RAW, htons(ETH_P_ALL));
    if (fd < 0) { perror("socket"); return 1; }
    struct sock_filter code[] = { BPF_STMT(BPF_RET | BPF_K, SNAPLEN) };   /* kernel-side truncation */
    struct sock_fprog prog = { 1, code };
    if (setsockopt(fd, SOL_SOCKET, SO_ATTACH_FILTER, &prog, sizeof prog) < 0) { perror("SO_ATTACH_FILTER"); return 1; }
    int ver = TPACKET_V3;
    if (setsockopt(fd, SOL_PACKET, PACKET_VERSION, &ver, sizeof ver) < 0) { perror("PACKET_VERSION"); return 1; }
    struct tpacket_req3 req; memset(&req, 0, sizeof req);
    req.tp_block_size = RING_BLOCK; req.tp_block_nr = BLOCK_NR; req.tp_frame_size = FRAME_SIZE;
    req.tp_frame_nr = (RING_BLOCK * BLOCK_NR) / FRAME_SIZE; req.tp_retire_blk_tov = 50;
    if (setsockopt(fd, SOL_PACKET, PACKET_RX_RING, &req, sizeof req) < 0) { perror("PACKET_RX_RING"); return 1; }
    uint8_t *ring = mmap(NULL, (size_t)RING_BLOCK * BLOCK_NR, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_LOCKED, fd, 0);
    if (ring == MAP_FAILED) ring = mmap(NULL, (size_t)RING_BLOCK * BLOCK_NR, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (ring == MAP_FAILED) { perror("mmap"); return 1; }
    struct sockaddr_ll ll; memset(&ll, 0, sizeof ll);
    ll.sll_family = AF_PACKET; ll.sll_protocol = htons(ETH_P_ALL); ll.sll_ifindex = (int)if_nametoindex(iface);
    if (!ll.sll_ifindex) { fprintf(stderr, "no such interface %s\n", iface); return 1; }
    if (bind(fd, (struct sockaddr *)&ll, sizeof ll) < 0) { perror("bind"); return 1; }

    struct pollfd pf[2] = { { .fd = fd, .events = POLLIN | POLLERR }, { .fd = 0, .events = POLLIN } };
    unsigned blk = 0; ring_fd = fd;
    while (!stop) {
        struct tpacket_block_desc *bd = (struct tpacket_block_desc *)(ring + (size_t)blk * RING_BLOCK);
        if (!(bd->hdr.bh1.block_status & TP_STATUS_USER)) {
            if (poll(pf, 2, 100) < 0 && errno != EINTR) break;
            if (pf[1].revents & (POLLHUP | POLLERR)) break;
            if (pf[1].revents & POLLIN && read_lines(ring_line)) break;
            continue;
        }
        double off = mono() - realt();                 /* packet timestamps are wall clock */
        struct tpacket3_hdr *ph = (struct tpacket3_hdr *)((uint8_t *)bd + bd->hdr.bh1.offset_to_first_pkt);
        for (unsigned i = 0; i < bd->hdr.bh1.num_pkts; i++) {
            double ts = ph->tp_sec + ph->tp_nsec / 1e9 + off;
            account((uint8_t *)ph + ph->tp_mac, ph->tp_snaplen, ph->tp_len, ts);
            ph = (struct tpacket3_hdr *)((uint8_t *)ph + ph->tp_next_offset);
        }
        bd->hdr.bh1.block_status = TP_STATUS_KERNEL;
        blk = (blk + 1) % BLOCK_NR;
    }
    munmap(ring, (size_t)RING_BLOCK * BLOCK_NR);
    close(fd);
    return 0;
}
