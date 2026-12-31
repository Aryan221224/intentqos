// SPDX-License-Identifier: MIT OR GPL-2.0
/*
 * iq-flow.bpf.c -- IntentQoS kernel flow engine (tc / cls_bpf, direct action).
 *
 * The same per-flow aggregates as iq-capture's packet loop, computed in the kernel as packets pass the
 * LAN interface, so no packet (not even a 96-byte header) is copied to user space. User space reads
 * the flow map once per window. The program also applies the engine's decisions in the same pass:
 * a flow with a verdict gets skb->mark (0x51000 + tin), skb->priority (the shaper class) and, if
 * enabled, a DSCP rewrite (which also drives the Wi-Fi access category through the QoS Map Set).
 *
 *   section tc_up_acct   LAN ingress (device -> internet): account as upload
 *   section tc_down_acct LAN egress  (internet -> device): account as download
 * and, only if the class decisions are to be applied here as well (iq-capture -M: needed when flows bypass
 * netfilter, which otherwise does this):
 *   section tc_up        as tc_up_acct, and set the mark
 *   section tc_down      as tc_down_acct, and mark + priority + DSCP (LAN is a single interface)
 *   section tc_mark      bridge egress, before the download shaper: mark + priority + DSCP only
 *   section tc_wan       WAN egress: priority + DSCP from the mark set at LAN ingress (upload shaper)
 *
 * On a plain LAN interface the download is counted before that interface's shaper, so its timestamps are taken
 * before the router's own download queue: the LAN round trip then includes that queue. With a LAN bridge (the
 * usual router layout) iq-capture counts on the bridge's member ports, after the shaper, which avoids this.
 *
 * What a packet costs here: headers are read in place, the timestamp option is looked for where practically every
 * TCP puts it, and round trips are only matched when a side echoes a new stamp.
 *
 * iq-capture makes the maps, loads the programs and attaches them itself (maps[] there must agree with the
 * definitions here), so a router needs neither tc nor libbpf for this. No libbpf headers are needed to build:
 * clang and the kernel UAPI headers only.
 *
 * Build:  clang -O2 -target bpfel -c iq-flow.bpf.c -o iq-flow.bpf.o   (little-endian routers: ARM, x86, mipsel)
 *         clang -O2 -target bpfeb -c iq-flow.bpf.c -o iq-flow-eb.bpf.o (big-endian MIPS)
 * Needs:  Linux 6.6+; or 5.3+ (bounded loops) with cls_bpf and clsact (OpenWrt: kmod-sched-bpf).
 * Licence: MIT OR GPL-2.0 (dual). The kernel treats "Dual MIT/GPL" as GPL-compatible; no GPL-only helper is used.
 */
#include <linux/bpf.h>
#include <linux/pkt_cls.h>
#include "iq-flow.h"

#define SEC(n) __attribute__((section(n), used))
#define INLINE static inline __attribute__((always_inline))

static void *(*map_lookup)(void *map, const void *key) = (void *)BPF_FUNC_map_lookup_elem;
static long (*map_update)(void *map, const void *key, const void *val, __u64 flags) = (void *)BPF_FUNC_map_update_elem;
static __u64 (*ktime_ns)(void) = (void *)BPF_FUNC_ktime_get_ns;
static long (*pull_data)(struct __sk_buff *skb, __u32 len) = (void *)BPF_FUNC_skb_pull_data;
static long (*load_bytes)(const struct __sk_buff *skb, __u32 off, void *to, __u32 len) = (void *)BPF_FUNC_skb_load_bytes;
static long (*store_bytes)(struct __sk_buff *skb, __u32 off, const void *from, __u32 len, __u64 flags) =
    (void *)BPF_FUNC_skb_store_bytes;
static long (*l3_csum_replace)(struct __sk_buff *skb, __u32 off, __u64 from, __u64 to, __u64 size) =
    (void *)BPF_FUNC_l3_csum_replace;

/* BTF-defined maps (libbpf style). The macros are libbpf's, written out here so no libbpf headers are needed. */
#define __uint(name, val) int (*name)[val]
#define __type(name, val) typeof(val) *name

struct { __uint(type, BPF_MAP_TYPE_LRU_HASH); __uint(max_entries, IQ_MAX_FLOWS); __type(key, struct iq_key);
         __type(value, struct iq_val); } iq_flows SEC(".maps");
struct { __uint(type, BPF_MAP_TYPE_HASH); __uint(max_entries, IQ_MAX_FLOWS); __type(key, struct iq_key);
         __type(value, __u32); } iq_verdict SEC(".maps");
struct { __uint(type, BPF_MAP_TYPE_ARRAY); __uint(max_entries, 1); __type(key, __u32); __type(value, struct iq_cfg); } iq_cfg SEC(".maps");
struct { __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY); __uint(max_entries, 1); __type(key, __u32); __type(value, struct iq_stats); } iq_stats SEC(".maps");     /* per CPU: no shared cache line to fight over */
struct { __uint(type, BPF_MAP_TYPE_ARRAY); __uint(max_entries, 1); __type(key, __u32); __type(value, struct iq_val); } iq_zero SEC(".maps");            /* never written: the new-flow template */
struct { __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY); __uint(max_entries, 1); __type(key, __u32);
         __type(value, struct iq_scratch); } iq_scratch SEC(".maps");

/* Plain adds, not atomic ones: a locked add costs ~20 ns and a packet touches about ten counters. Two CPUs
 * updating one flow at the same instant can lose an increment; packets of one flow are normally handled by
 * one CPU at a time (RSS/RPS hash by flow), and these are statistics, not billing. */
#define ADD(p, n) (*(p) += (n))

#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#define NET16(x) __builtin_bswap16(x)
#define NET32(x) __builtin_bswap32(x)
#else
#define NET16(x) (x)
#define NET32(x) (x)
#endif
#define U16(p) (*(const __u16 *)(p))
#define U32(p) (*(const __u32 *)(p))
INLINE __u32 be32(const __u8 *b) { return ((__u32)b[0] << 24) | ((__u32)b[1] << 16) | ((__u32)b[2] << 8) | b[3]; }

INLINE int in_lan4(const struct iq_cfg *c, __u32 v) {
#pragma unroll
    for (int i = 0; i < 4; i++)
        if ((__u32)i < c->n4 && (v & c->net4[i][1]) == c->net4[i][0]) return 1;
    return 0;
}

INLINE int in_lan6(const struct iq_cfg *c, __u64 hi, __u64 lo) {
#pragma unroll
    for (int i = 0; i < 4; i++)
        if ((__u32)i < c->n6 && (hi & c->net6[i][2]) == c->net6[i][0] && (lo & c->net6[i][3]) == c->net6[i][1]) return 1;
    return 0;
}

/* Rewrite DSCP, keeping the ECN bits (an L4S or classic-ECN flow keeps its codepoint). */
INLINE void set_dscp(struct __sk_buff *skb, __u32 l3, int fam, const __u8 *ip, __u8 dscp) {
    if (dscp > 63) return;
    if (fam == 4) {
        __u8 tos = (__u8)((dscp << 2) | (ip[1] & 3));
        if (tos == ip[1]) return;
        __u16 old, nw; __u8 w[2] = { ip[0], tos };
        __builtin_memcpy(&old, ip, 2);
        __builtin_memcpy(&nw, w, 2);
        l3_csum_replace(skb, l3 + 10, old, nw, 2);
        store_bytes(skb, l3 + 1, &tos, 1, 0);
    } else {
        /* IPv6 traffic class = DSCP(6) ECN(2), spread over the low nibble of byte 0 and the high nibble of byte 1 */
        __u8 tc_old = (__u8)(((ip[0] & 0x0F) << 4) | (ip[1] >> 4));
        __u8 tc_new = (__u8)((dscp << 2) | (tc_old & 3));
        __u8 w[2] = { (__u8)((ip[0] & 0xF0) | (tc_new >> 4)), (__u8)((ip[1] & 0x0F) | ((tc_new & 0x0F) << 4)) };
        if (tc_new == tc_old) return;
        store_bytes(skb, l3, w, 2, 0);
    }
}

INLINE struct iq_half *half(struct iq_val *v, __u32 gen) {
    struct iq_half *h = &v->w[gen & 1];
    if (h->gen != gen) {              /* first packet of a new window in this half: start it from zero */
        __builtin_memset(h, 0, sizeof(*h));
        h->gen = gen;
        h->dscp_up = 255;
    }
    return h;
}

#define ACCOUNT 1
#define MARK 2
#define NEXT TC_ACT_UNSPEC            /* go on: other programs on the same interface get their turn */

INLINE int handle(struct __sk_buff *skb, int up, int mode) {
    __u32 z = 0;
    struct iq_cfg *cfg = map_lookup(&iq_cfg, &z);
    struct iq_stats *st = map_lookup(&iq_stats, &z);
    if (!cfg || !st) return NEXT;

    const __u8 *b = (const __u8 *)(long)skb->data, *end = (const __u8 *)(long)skb->data_end;
    __u32 need = skb->len < 94 ? skb->len : 94;           /* Ethernet, one VLAN tag, IPv6 or IPv4 with options, TCP */
    if ((__u32)(end - b) < need) {                        /* (nearly always in the first piece already) */
        if (pull_data(skb, need)) return NEXT;
        b = (const __u8 *)(long)skb->data; end = (const __u8 *)(long)skb->data_end;
    }
    if (b + 34 > end) return NEXT;
    __u16 etype = U16(b + 12);
    __u32 l3 = 14;
    if (etype == NET16(0x8100) || etype == NET16(0x88A8)) { etype = U16(b + 16); l3 = 18; }
    const __u8 *ip = b + l3, *th;
    struct iq_key k = {};
    __u32 tos, iplen, proto, hl, frag;
    int fam;
    if (etype == NET16(0x0800)) {
        if (ip + 20 > end) return NEXT;
        __u32 s = U32(ip + 12), d = U32(ip + 16);
        if (cfg->n4 && (up ? (!in_lan4(cfg, s) || in_lan4(cfg, d)) : (!in_lan4(cfg, d) || in_lan4(cfg, s)))) goto skip;
        *(__u32 *)k.lan = up ? s : d;
        *(__u32 *)k.rem = up ? d : s;
        tos = ip[1];
        iplen = NET16(U16(ip + 2));
        frag = U16(ip + 6) & NET16(0x1FFF);
        proto = ip[9];
        hl = (ip[0] & 0x0F) * 4;
        fam = 4;
    } else if (etype == NET16(0x86DD)) {
        if (ip + 40 > end) return NEXT;
        __u64 a[4];
        __builtin_memcpy(a, ip + 8, 32);
        if (cfg->n6 && (up ? (!in_lan6(cfg, a[0], a[1]) || in_lan6(cfg, a[2], a[3]))
                           : (!in_lan6(cfg, a[2], a[3]) || in_lan6(cfg, a[0], a[1])))) goto skip;
        ((__u64 *)k.lan)[0] = up ? a[0] : a[2]; ((__u64 *)k.lan)[1] = up ? a[1] : a[3];
        ((__u64 *)k.rem)[0] = up ? a[2] : a[0]; ((__u64 *)k.rem)[1] = up ? a[3] : a[1];
        tos = ((ip[0] & 0x0F) << 4) | (ip[1] >> 4);
        iplen = NET16(U16(ip + 4)) + 40;
        proto = ip[6];
        hl = 40; frag = 0;
        fam = 6;
#pragma unroll
        for (int i = 0; i < 4; i++) {   /* hop-by-hop, routing, fragment, AH, destination options */
            if (proto != 0 && proto != 43 && proto != 44 && proto != 51 && proto != 60) break;
            __u8 xh[4];
            if (load_bytes(skb, l3 + hl, xh, 4)) return NEXT;
            if (proto == 44) {
                frag = ((xh[2] << 8) | xh[3]) & 0xFFF8;
                hl += 8;
            } else if (proto == 51) {
                hl += (xh[1] + 2) * 4;
            } else {
                hl += (xh[1] + 1) * 8;
            }
            proto = xh[0];
        }
    } else {
        return NEXT;
    }

    __u32 sport = 0, dport = 0, flags = 0, seq = 0, tsval = 0, tsecr = 0;
    int paylen = -1, spin = -1;
    if (!frag && (proto == 6 || proto == 17)) {
        if (hl > 200) { __u8 p[4]; if (!load_bytes(skb, l3 + hl, p, 4)) { sport = (p[0] << 8) | p[1]; dport = (p[2] << 8) | p[3]; } goto ports; }
        th = ip + hl;
        if (th + 8 > end) goto ports;
        sport = NET16(U16(th)); dport = NET16(U16(th + 2));
        if (proto == 17) {
            if ((sport == 443 || dport == 443) && th + 9 <= end && (th[8] & 0xC0) == 0x40) spin = (th[8] >> 5) & 1;
        } else if (th + 20 <= end) {
            seq = NET32(U32(th + 4)); flags = th[13];
            __u32 doff = (th[12] >> 4) * 4;
            paylen = (int)iplen - (int)hl - (int)doff;
            if (doff >= 32 && th + 32 <= end && U32(th + 20) == NET32(0x0101080A)) {
                tsval = NET32(U32(th + 24)); tsecr = NET32(U32(th + 28));      /* NOP NOP timestamp: data and ACKs of all common stacks */
            } else if (doff > 20 && doff <= 60) {
                __u32 optlen = doff - 20;
                struct iq_scratch *sc = map_lookup(&iq_scratch, &z);
                if (sc && optlen <= 40 && !load_bytes(skb, l3 + hl + 20, sc->opt, optlen)) {
                    __u8 *o = sc->opt;
                    __u32 i = 0;
                    /* At most 8 options: real stacks put the timestamp within the first four (SYN: MSS SACK-OK TS
                     * NOP WS). Unrolled, with i kept small, so the verifier stays linear. */
#pragma unroll
                    for (int n = 0; n < 8; n++) {
                        if (i + 1 >= optlen) break;
                        __u8 kind = o[i & 63];
                        if (kind == 0) break;
                        if (kind == 1) { i = (i + 1) & 63; continue; }
                        __u8 len = o[(i + 1) & 63];
                        if (len < 2) break;
                        if (kind == 8) {
                            if (len == 10 && i + 10 <= optlen) {
                                __u8 t[8];
#pragma unroll
                                for (int j = 0; j < 8; j++) t[j] = o[(i + 2 + j) & 63];
                                tsval = be32(t); tsecr = be32(t + 4);
                            }
                            break;
                        }
                        i = (i + len) & 127;
                    }
                }
            }
        }
    }
ports:
    k.fam = (__u8)fam;
    k.proto = (__u8)proto;
    k.lport = (__u16)(up ? sport : dport);
    k.rport = (__u16)(up ? dport : sport);

    if (!(mode & ACCOUNT)) goto verdict;
    __u64 now = ktime_ns();
    st->packets++;
    st->bytes += iplen;
    struct iq_val *v = map_lookup(&iq_flows, &k);
    if (!v) {
        void *tpl = map_lookup(&iq_zero, &z);
        if (!tpl) goto verdict;
        map_update(&iq_flows, &k, tpl, BPF_NOEXIST);      /* EEXIST if another CPU inserted it first: fine */
        v = map_lookup(&iq_flows, &k);
        if (!v) { st->insert_failed++; goto verdict; }
        if (v->first == 0) v->first = now;
    }
    v->last = now;
    struct iq_half *w = half(v, cfg->gen);
    __u64 sz = iplen;
    if (up) {
        ADD(&v->pk_up, 1); ADD(&v->by_up, sz); ADD(&w->pk_up, 1); ADD(&w->by_up, sz); ADD(&w->sq_up, sz * sz);
        if (sz > w->mx_up) w->mx_up = sz;
        if (v->last_up) { __u64 d = (now - v->last_up) / 1000; ADD(&w->iat_n_up, 1); ADD(&w->iat_s_up, d); ADD(&w->iat_q_up, d * d); }
        v->last_up = now;
    } else {
        ADD(&v->pk_dn, 1); ADD(&v->by_dn, sz); ADD(&w->pk_dn, 1); ADD(&w->by_dn, sz); ADD(&w->sq_dn, sz * sz);
        if (sz > w->mx_dn) w->mx_dn = sz;
        if (v->last_dn) { __u64 d = (now - v->last_dn) / 1000; ADD(&w->iat_n_dn, 1); ADD(&w->iat_s_dn, d); ADD(&w->iat_q_dn, d * d); }
        v->last_dn = now;
    }
    if (sz < 300) ADD(&w->small, 1); else if (sz > 1200) ADD(&w->large, 1);
    __u32 ecn = tos & 3;
    if (ecn == 2) ADD(&w->ect0, 1); else if (ecn == 1) ADD(&w->ect1, 1); else if (ecn == 3) ADD(&w->ce, 1);
    if (up && (w->dscp_up == 255 || (tos >> 2) > w->dscp_up)) w->dscp_up = tos >> 2;
    if (sz >= IQ_VID_MIN) {
        __u64 lv = up ? v->vid_up : v->vid_dn;
        if (lv == 0 || now - lv > IQ_VID_GAP_NS) { if (up) ADD(&w->fr_up, 1); else ADD(&w->fr_dn, 1); }
        if (up) v->vid_up = now; else v->vid_dn = now;
    }
    if (paylen > 0) {                                     /* retransmission (or reordering): no new data */
        __u32 e = seq + (__u32)paylen;
        if (up) {
            if (v->seq_ok_up && (int)(e - v->seq_hi_up) <= 0) ADD(&w->retx_up, 1); else { v->seq_hi_up = e; v->seq_ok_up = 1; }
        } else {
            if (v->seq_ok_dn && (int)(e - v->seq_hi_dn) <= 0) ADD(&w->retx_dn, 1); else { v->seq_hi_dn = e; v->seq_ok_dn = 1; }
        }
    }
    if (tsval) {                                          /* passive RTT from TCP timestamps (ePPing method) */
        __u32 *echoed = up ? &v->last_ecr_up : &v->last_ecr_dn;
        if (tsecr != *echoed) {                             /* 1. it echoes something new: a stamp the other side sent? */
            __u32 *their_v = up ? v->tsd_v : v->tsu_v;
            __u64 *their_t = up ? v->tsd_t : v->tsu_t;
            __u64 t0 = 0;
            *echoed = tsecr;
#pragma unroll
            for (int i = 0; i < IQ_TS_SLOTS; i++) {
                if (t0 || !their_v[i]) continue;
                if (now - their_t[i] > IQ_TS_MAX_AGE_NS) { their_v[i] = 0; continue; }
                if (their_v[i] == tsecr) t0 = their_t[i];
            }
            if (t0) {
                __u64 us = (now - t0) / 1000;
                if (up) {
                    ADD(&w->rl_n, 1); ADD(&w->rl_s, us);
                    if (w->rl_min == 0 || us < w->rl_min) w->rl_min = us;
                    if (us > w->rl_max) w->rl_max = us;
                } else {
                    ADD(&w->rw_n, 1); ADD(&w->rw_s, us);
                    if (w->rw_min == 0 || us < w->rw_min) w->rw_min = us;
                    if (us > w->rw_max) w->rw_max = us;
                }
#pragma unroll
                for (int i = 0; i < IQ_TS_SLOTS; i++)      /* this stamp and older ones are answered */
                    if (their_v[i] && their_t[i] <= t0) their_v[i] = 0;
                __u64 g = (now - t0) / IQ_TS_SLOTS;
                g = g < IQ_TS_GAP_MIN_NS ? IQ_TS_GAP_MIN_NS : g > IQ_TS_GAP_MAX_NS ? IQ_TS_GAP_MAX_NS : g;
                if (up) v->ts_gap_dn = g; else v->ts_gap_up = g;
            }
        }
        __u32 *last = up ? &v->last_tsv_up : &v->last_tsv_dn;
        if (tsval != *last) {                               /* 2. the first packet with a new stamp of this side: one per gap */
            *last = tsval;
            if (now >= (up ? v->ts_next_up : v->ts_next_dn)) {
                __u32 *mine_v = up ? v->tsu_v : v->tsd_v;
                __u64 *mine_t = up ? v->tsu_t : v->tsd_t;
                __u64 gap = up ? v->ts_gap_up : v->ts_gap_dn, ot = ~0ULL;
                int slot = -1, oldest = 0;
                if (gap == 0) gap = IQ_TS_GAP_MIN_NS;
#pragma unroll
                for (int i = 0; i < IQ_TS_SLOTS; i++) {
                    if (slot < 0 && !mine_v[i]) slot = i;
                    if (mine_t[i] < ot) { ot = mine_t[i]; oldest = i; }
                }
                if (slot < 0) {                             /* all busy: the RTT is longer than the slots span */
                    slot = oldest;
                    gap = gap * 2 > IQ_TS_GAP_MAX_NS ? IQ_TS_GAP_MAX_NS : gap * 2;
                }
                slot &= IQ_TS_SLOTS - 1;
                mine_v[slot] = tsval;
                mine_t[slot] = now;
                if (up) { v->ts_next_up = now + gap; v->ts_gap_up = gap; }
                else    { v->ts_next_dn = now + gap; v->ts_gap_dn = gap; }
            }
        }
    }
    if (spin >= 0 && !up) {                               /* QUIC spin-bit edges, server -> device */
        if (v->spin_seen && (__u8)spin != v->spin_last) {
            __u64 us = (now - v->spin_t) / 1000;
            if (us >= 1000 && us <= 2000000) { ADD(&w->sp_n, 1); ADD(&w->sp_s, us); }
        }
        if (!v->spin_seen || (__u8)spin != v->spin_last) { v->spin_t = now; v->spin_last = (__u8)spin; v->spin_seen = 1; }
    }
    if (v->early_n < IQ_EARLY_N) {
        __u32 j = v->early_n & (IQ_EARLY_N - 1);
        v->e_t[j] = (__u32)((now - v->first) / 1000);
        v->e_size[j] = (__u16)(sz > 65535 ? 65535 : sz);
        v->e_dir[j] = (__u8)up;
        v->early_n++;
    }
    if (flags & 0x02) v->syn = 1;
    if (flags & 0x05) v->fin = 1;

verdict:;
    if (!(mode & MARK)) return NEXT;
    __u32 *tin = map_lookup(&iq_verdict, &k);
    if (tin && *tin < IQ_TINS) {
        __u32 t = *tin & 7;
        skb->mark = IQ_MARK_BASE + t;                    /* survives forwarding: the WAN program reads it */
        if (!up) {
            skb->priority = cfg->prio[t];                 /* LAN egress runs before the download shaper */
            if (cfg->mark_dscp) {
                __u8 two[2];
                if (!load_bytes(skb, l3, two, 2)) set_dscp(skb, l3, fam, two, cfg->dscp[t]);
            }
        }
    }
    return NEXT;
skip:
    st->skipped++;
    return NEXT;
}

SEC("tc_up_acct") int iq_up_acct(struct __sk_buff *skb) { return handle(skb, 1, ACCOUNT); }
SEC("tc_up") int iq_up(struct __sk_buff *skb) { return handle(skb, 1, ACCOUNT | MARK); }
SEC("tc_down") int iq_down(struct __sk_buff *skb) { return handle(skb, 0, ACCOUNT | MARK); }
/* LAN bridge (OpenWrt br-lan): mark on the bridge's egress, BEFORE its download shaper, and account on each
 * member port's egress, AFTER it, so the LAN round trip is the Wi-Fi/cable alone, as with the packet ring. */
SEC("tc_mark") int iq_mark(struct __sk_buff *skb) { return handle(skb, 0, MARK); }
SEC("tc_down_acct") int iq_down_acct(struct __sk_buff *skb) { return handle(skb, 0, ACCOUNT); }

SEC("tc_wan") int iq_wan(struct __sk_buff *skb) {
    __u32 z = 0, t = skb->mark - IQ_MARK_BASE;
    if (t >= IQ_TINS) return NEXT;
    struct iq_cfg *cfg = map_lookup(&iq_cfg, &z);
    if (!cfg) return NEXT;
    skb->priority = cfg->prio[t & 7];                     /* upload shaper class */
    if (!cfg->mark_dscp) return NEXT;
    __u32 l3 = cfg->wan_l2 ? 14 : 0;
    __u8 ip[2];
    if (load_bytes(skb, l3, ip, 2)) return NEXT;
    int fam = (ip[0] >> 4) == 4 ? 4 : (ip[0] >> 4) == 6 ? 6 : 0;
    if (fam) set_dscp(skb, l3, fam, ip, cfg->dscp[t & 7]);
    return NEXT;
}

char _license[] SEC("license") = "Dual MIT/GPL";
