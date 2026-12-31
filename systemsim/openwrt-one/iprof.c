/*
 * iprof.c: counts the instructions an emulated machine executes, per piece of code (QEMU TCG plugin, 8.2 interface).
 *
 * Time in an emulator says little about the real chip: reading the clock or setting a timer costs QEMU thousands of
 * instructions of its own, so whatever does that often looks far too expensive. The number of instructions the guest
 * executes has no such error: the same program executes the same instructions on a real Cortex-A53 (how fast it does,
 * caches included, it does not say).
 *
 *   cc -O2 -fPIC -shared -fvisibility=hidden -o iprof.so iprof.c -lpthread
 *   qemu-system-aarch64 ... -plugin iprof.so,dir=DIR
 *
 * When DIR/snap appears, DIR/out gets one line per block of kernel code, "address instructions" since the start, with all
 * programs together at address 0, and DIR/snap goes. instructions.py asks for two of these and takes the difference.
 * Licence: MIT (the few declarations below follow QEMU's plugin interface).
 */
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define EXPORT __attribute__((visibility("default")))
typedef uint64_t qemu_plugin_id_t;
typedef struct { const char *target_name; struct { int min, cur; } version; int system_emulation; union { struct { int smp_vcpus, max_vcpus; } system; }; } qemu_info_t;
struct qemu_plugin_tb;
enum qemu_plugin_cb_flags { QEMU_PLUGIN_CB_NO_REGS };
typedef void (*trans_cb)(qemu_plugin_id_t, struct qemu_plugin_tb *);
typedef void (*udata_cb)(unsigned int, void *);
void qemu_plugin_register_vcpu_tb_trans_cb(qemu_plugin_id_t, trans_cb);
void qemu_plugin_register_vcpu_tb_exec_cb(struct qemu_plugin_tb *, udata_cb, enum qemu_plugin_cb_flags, void *);
size_t qemu_plugin_tb_n_insns(const struct qemu_plugin_tb *);
uint64_t qemu_plugin_tb_vaddr(const struct qemu_plugin_tb *);
EXPORT int qemu_plugin_version = 1;

#define N (1 << 21)
struct block { uint64_t at; uint32_t n, used; uint64_t runs[2]; } __attribute__((aligned(64)));
static struct block *tab; static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER; static char dir[512];

static void run(unsigned int cpu, void *u) { ((struct block *)u)->runs[cpu & 1]++; }
static void trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb) {
    (void)id;
    uint64_t at = qemu_plugin_tb_vaddr(tb); uint32_t n = (uint32_t)qemu_plugin_tb_n_insns(tb);
    if (at < 0xffff000000000000ull) at = 0;                  /* programs: all together (their addresses change with every start) */
    pthread_mutex_lock(&m);
    uint64_t h = (at * 0x9E3779B97F4A7C15ull + n) >> 43;
    struct block *b;
    for (;;) { b = &tab[h & (N - 1)]; if (!b->used) { b->used = 1; b->at = at; b->n = n; break; } if (b->at == at && b->n == n) break; h++; }
    pthread_mutex_unlock(&m);
    qemu_plugin_register_vcpu_tb_exec_cb(tb, run, QEMU_PLUGIN_CB_NO_REGS, b);
}
static void *watch(void *x) {
    (void)x; char snap[600], out[600], tmp[600];
    snprintf(snap, sizeof snap, "%s/snap", dir); snprintf(out, sizeof out, "%s/out", dir); snprintf(tmp, sizeof tmp, "%s/tmp", dir);
    for (;;) {
        usleep(20000);
        if (access(snap, F_OK)) continue;
        FILE *f = fopen(tmp, "w"); if (!f) continue;
        uint64_t all = 0;
        for (int i = 0; i < N; i++) if (tab[i].used) {
            uint64_t r = (tab[i].runs[0] + tab[i].runs[1]) * tab[i].n; if (!r) continue;
            all += r; fprintf(f, "%llx %llu\n", (unsigned long long)tab[i].at, (unsigned long long)r);
        }
        fprintf(f, "total %llu\n", (unsigned long long)all); fclose(f); rename(tmp, out); unlink(snap);
    }
    return NULL;
}
EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t *info, int argc, char **argv) {
    (void)info; strcpy(dir, "/tmp");
    for (int i = 0; i < argc; i++) if (!strncmp(argv[i], "dir=", 4)) snprintf(dir, sizeof dir, "%s", argv[i] + 4);
    tab = calloc(N, sizeof *tab); if (!tab) return -1;
    pthread_t t; pthread_create(&t, NULL, watch, NULL);
    qemu_plugin_register_vcpu_tb_trans_cb(id, trans);
    return 0;
}
