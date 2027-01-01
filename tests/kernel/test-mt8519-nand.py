#!/usr/bin/env python3
"""Exercise the MT8519 NANDX feature setup and MTD resume failures on the host.

After applying the kernel patches, run on your computer with cc installed:
    python3 tests/kernel/test-mt8519-nand.py [path/to/linux]
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


STUBS = r"""
#include <assert.h>
#include <string.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint8_t u8;
typedef uint64_t u64;
typedef unsigned int u32;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) (BIT((h) + 1) - BIT(l))
struct nand_device {
    u64 id;
    int id_len, page_size, spare_size;
    struct { int ecc_req; } *endurance;
    struct { int set_feature, get_feature, reset; } *cmds;
    struct { int tFEAT, tRST; } *array_timing;
    struct { u8 array_busy, write_protect, program_fail, erase_fail; } *status;
};
struct nfi_format { int page_size, spare_size, ecc_req; };
struct nfi {
    int (*resume)(struct nfi *);
    int (*set_format)(struct nfi *, struct nfi_format *);
    int (*reset)(struct nfi *);
    int (*send_cmd)(struct nfi *, short);
    int (*send_addr)(struct nfi *, int, int, int, int);
    int (*trigger)(struct nfi *);
    int (*read_bytes)(struct nfi *, u8 *, int);
    int (*write_bytes)(struct nfi *, u8 *, int);
    int (*wait_ready)(struct nfi *, int, int);
};
struct device_spi {
    struct nand_device dev;
    struct {
        struct { u8 addr, bp_start_bit, bp_end_bit; } protect;
        struct { u8 addr, ecc_en_bit; } config;
        struct { u8 addr; } status;
    } feature;
    struct { int write_enable; } *extend_cmds;
};
struct nand_base {
    struct nfi *nfi;
    int (*reset)(struct nand_base *);
    int (*write_enable)(struct nand_base *);
    struct nand_device *dev;
    int (*get_feature)(struct nand_base *, u8, u8 *, int);
    int (*set_feature)(struct nand_base *, u8, u8 *, int);
    int (*read_status)(struct nand_base *);
    int (*program_data)(struct nand_base *, int, int, u8 *, u8 *);
    int (*program_page)(struct nand_base *, int);
    int (*erase_block)(struct nand_base *, int);
    void (*addressing)(struct nand_base *, int *, int *);
};
struct nand_chip { struct nand_base *nand; };
struct nand_spi { bool ondie_ecc; struct nand_base *parent; };
static struct nand_spi spi_state;
#define base_to_spi(n) (&spi_state)
#define NAND_WAIT_BUSY 1
#define SNFI_MAC_MODE 0
#define READY_TIMEOUT 4
static u64 tick;
static u64 get_current_time_us(void) { return tick++; }
#define device_to_spi(d) ((struct device_spi *)(d))

static u8 reg[256];
static int reads, writes, fail_read, fail_write, lose_buf;
enum { RESET = 0xff, GET = 0x0f, SET = 0x1f, WREN = 0x06, STATUS = 0xc0 };
static int waits, formats, format_error, wait_error;
static int reset_error, cmd_error, trigger_error, reset_wait_error;
static int triggers, reset_waits, polls, fail_poll, busy_polls;
static int poll_error = -EIO;
static int cmd, address, set_commands;
static bool fail_set_reset, after_wren, checked_wren;
static int set_addresses, resume_error, mac_error;
static bool fail_set_mode, fail_set_cmd, fail_set_addr;
static int nand_spi_set_op_mode(struct nand_base *n, u8 mode)
{
    if (fail_set_mode && checked_wren) {
        fail_set_mode = false;
        return -EINVAL;
    }
    return 0;
}

/* Exercise the real SNFI resume and MAC read cleanup with fake MMIO. */
enum { SNF_SNF_CNFG, SNF_MISC_CTL, SNF_MAC_OUTL, SNF_MAC_INL };
static u8 mmio[4];
#define writel(value, addr) (*(u8 *)(addr) = (value))
struct nfi_base { struct nfi nfi; struct { void *nfi_regs; } res; };
struct nfi_spi { struct nfi_base *parent; unsigned tx_count, snf_conf, misc_ctl; };
static int restore(struct nfi *n)
{
    after_wren = checked_wren = false;
    return resume_error;
}
static struct nfi_base controller = { .nfi.resume = restore, .res.nfi_regs = mmio };
static struct nfi_spi snfi = { &controller, 0, 1, 2 };
#define nfi_to_base(n) (&controller)
static struct nfi_spi *base_to_snfi(struct nfi_base *nb) { return &snfi; }
static int snfi_mac_op(struct nfi_base *nb) { return mac_error; }
static void snfi_read_mac(struct nfi_spi *spi, u8 *data, int count)
{
    assert(spi->tx_count == 2 && count == 1);
    *data = 0x5a;
}

static int reset_nfi(struct nfi *n)
{
    if (fail_set_reset && checked_wren) {
        fail_set_reset = false;
        return -ETIMEDOUT;
    }
    return reset_error;
}
static int command(struct nfi *n, short op)
{
    cmd = op;
    if (op == SET) {
        set_commands++;
        if (fail_set_cmd)
            return -EIO;
    }
    return cmd_error;
}
static int send_addr(struct nfi *n, int addr, int a, int b, int c)
{
    if (cmd == SET) {
        set_addresses++;
        if (fail_set_addr)
            return -ERANGE;
    }
    address = addr;
    return 0;
}
static int trigger(struct nfi *n)
{
    after_wren = cmd == WREN;
    checked_wren = false;
    triggers++;
    return trigger_error;
}
static int read_bytes(struct nfi *n, u8 *val, int count)
{
    assert(cmd == GET && count == 1);
    if (address == STATUS) {
        if (++polls == fail_poll) {
            /* Even a plausible ready byte is invalid on transfer failure. */
            *val = 0;
            return poll_error;
        }
        checked_wren = after_wren;
        *val = reg[STATUS] | (polls <= busy_polls ? BIT(0) : 0);
        return 0;
    }
    if (++reads == fail_read)
        return -EIO;
    if (reads == lose_buf)
        reg[0xb0] &= ~BIT(3);
    *val = reg[address];
    return 0;
}
static int write_bytes(struct nfi *n, u8 *val, int count)
{
    if (++writes == fail_write)
        return -ETIMEDOUT;
    reg[address] = *val;
    return 0;
}
static int wait_ready(struct nfi *n, int type, int timeout)
{
    if (cmd == RESET) {
        reset_waits++;
        return reset_wait_error;
    }
    if (cmd == GET)
        return 0;
    assert(cmd == SET);
    waits++;
    return wait_error;
}
static int set_format(struct nfi *n, struct nfi_format *fmt)
{
    formats++;
    return format_error;
}
"""

MTD = r"""
typedef long long loff_t;
struct device { struct device *parent; void *data; };
struct mtd_info {
    struct device dev;
    void *priv;
    int bitflip_threshold, erasesize;
    struct { int badblocks; } ecc_stats;
};
struct mtd_oob_ops { u8 *datbuf, *oobbuf; size_t len, retlen, ooblen; };
struct erase_info { u64 addr, len, fail_addr; };
struct nandx_nfc { int lock, clk; struct { u32 block_size; } info; };
#define ENANDERASE 1001
#define ENANDWP 1002
#define pr_err(...) ((void)0)
#define pr_info(...) ((void)0)
#define dev_get_drvdata(dev) ((dev)->data)
static int refs, clocks, locks, io, busy, active, clock_error;
static struct nand_chip chip;
struct nand_ops { int row, col, status; u8 *data, *oob; };
#define ENANDWRITE 1003
#define min_t(t, a, b) ((a) < (b) ? (a) : (b))
#define nand_chip_erase_prepare(...) ((void)0)
static void addressing(struct nand_base *n, int *row, int *col) {}
static int program_data(struct nand_base *n, int row, int col, u8 *data, u8 *oob) { return 0; }
static int completed;
static int complete(struct nand_base *n, int row) { completed++; return 0; }
static int nandx_resume(void) { return nand_chip_spi_resume(&chip); }
static int nandx_enable_clk(int *clk)
{
    if (clock_error)
        return clock_error;
    assert(!clocks);
    clocks++;
    return 0;
}
static void nandx_disable_clk(int *clk) { assert(clocks == 1); clocks--; }
static int nandx_runtime_resume(struct device *dev);
/* Model the PM reference contracts, including an already active controller. */
static int pm_runtime_get_sync(struct device *dev)
{
    refs++;
    return active ? 1 : nandx_runtime_resume(dev);
}
int pm_runtime_resume_and_get(struct device *dev)
{
    int ret = pm_runtime_get_sync(dev);
    if (ret < 0) {
        refs--;
        return ret;
    }
    return 0;
}
static void mutex_lock(int *lock) { assert(!locks); locks++; }
static void mutex_unlock(int *lock) { assert(locks == 1); locks--; }
#define pm_runtime_mark_last_busy(dev) (busy++)
#define pm_runtime_put_autosuspend(dev) (refs--)
static int nand_operation(struct mtd_info *mtd, loff_t offset, size_t size,
                          size_t *retlen, u8 *data, u8 *oob, bool read)
{
    io++;
    return 0;
}
static int bbt_is_bad(void *info, u64 offset) { io++; return 0; }
static int bbt_mark_bad(void *info, u64 offset) { io++; return 0; }
static int nand_unmarkbad_bbt(void *info, u64 offset) { io++; return 0; }
static int nandx_erase(u64 offset, u32 size) { io++; return 0; }
#define nandx_sync() (io++)
"""

CASES = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); return 1; } } while (0)
#define FAILED(call, error) do { \
    int result = (call); \
    if (result != (error)) { \
        fprintf(stderr, "%s returned %d, expected %d (I/O %d, waits %d, clocks %d)\n", \
                #call, result, error, io, waits, clocks); \
        return 1; \
    } \
    CHECK(!io && !refs && !locks && !clocks && !busy); \
} while (0)
int main(void)
{
    struct device_spi part = {
        .dev = { .id = 0x23baef, .id_len = 3 }, /* W25N04KW */
        .feature = { {0xa0, 2, 6}, {0xb0, 4}, {STATUS} }
    };
    struct nfi nfi = { snfi_resume, set_format, reset_nfi, command, send_addr,
                       trigger, read_bytes, write_bytes, wait_ready };
    struct nand_base parent = {
        .reset = nand_base_reset, .get_feature = nand_base_get_feature,
        .set_feature = nand_base_set_feature
    };
    struct nand_base nand = {
        .nfi = &nfi, .dev = &part.dev, .reset = nand_spi_reset,
        .write_enable = nand_spi_write_enable, .read_status = nand_spi_read_status,
        .get_feature = nand_spi_get_feature, .set_feature = nand_spi_set_feature,
        .addressing = addressing, .program_data = program_data,
        .program_page = complete, .erase_block = complete
    };
    struct nandx_nfc nfc = { .info.block_size = 4096 };
    struct mtd_info mtd = { .priv = &nfc };
    struct device device = { .data = &mtd };
    struct erase_info erase = { .len = 4096 };
    u8 buf[8] = {0};
    struct mtd_oob_ops ops = { .oobbuf = buf, .ooblen = sizeof(buf) };
    size_t len = 0;
    int attempts;

    part.dev.endurance = &(typeof(*part.dev.endurance)){0};
    part.dev.cmds = &(typeof(*part.dev.cmds)){SET, GET, RESET};
    part.extend_cmds = &(typeof(*part.extend_cmds)){WREN};
    part.dev.status = &(typeof(*part.dev.status)){BIT(0), BIT(1), BIT(3), BIT(2)};
    reg[STATUS] = BIT(1);
    part.dev.array_timing = &(typeof(*part.dev.array_timing)){0};
    spi_state.parent = &parent;
    chip.nand = &nand;
    mtd.dev.parent = &device;

    /* A timed-out GET must not copy data or prefix the next command. */
    u8 value = 0xa5;
    snfi.tx_count = 2;
    mac_error = -ETIMEDOUT;
    CHECK(snfi_read_bytes(&nfi, &value, 1) == -ETIMEDOUT);
    CHECK(!snfi.tx_count && value == 0xa5);
    snfi.tx_count += 2;
    mac_error = 0;
    CHECK(!snfi_read_bytes(&nfi, &value, 1));
    CHECK(!snfi.tx_count && value == 0x5a && mmio[SNF_MAC_OUTL] == 2);

    resume_error = -EIO;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(!mmio[SNF_SNF_CNFG] && !mmio[SNF_MISC_CTL] && !triggers);
    resume_error = 0;

    /* Stop at the failing reset step, before configuration or MTD I/O. */
    trigger_error = -ETIMEDOUT;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -ETIMEDOUT);
    CHECK(triggers == 1 && !reset_waits && !polls);
    trigger_error = 0;
    reset_error = -EAGAIN;
    FAILED(nand_read(&mtd, 0, sizeof(buf), &len, buf), -EAGAIN);
    reset_error = 0;
    cmd_error = -EIO;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(triggers == 1 && !reset_waits && !polls);
    cmd_error = 0;
    reset_wait_error = -EBUSY;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EBUSY);
    CHECK(reset_waits == 1 && !polls);
    reset_wait_error = 0;

    /* Fail the first status read, then the read after one busy sample. */
    fail_poll = 1;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(polls == 1 && !reads && !writes && !formats);
    busy_polls = 2;
    fail_poll = 3;
    FAILED(nand_read(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(polls == 3 && !reads && !writes && !formats);
    busy_polls = polls + 10;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EBUSY);
    busy_polls = polls + 1;
    CHECK(!nand_spi_reset(&nand) && polls == busy_polls + 1);

    /* A write-enable status error must stop the feature write too. */
    reg[0xa0] = 0x7c;
    fail_poll = polls + 2;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(polls == fail_poll && !writes && !formats);

    /* Inject setup errors only after WREN and its status read. */
    fail_set_mode = true;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EINVAL);
    CHECK(!fail_set_mode && !set_commands && !writes && !waits && !formats);

    /* Fail the reset after WREN status succeeds, just before SET FEATURE. */
    fail_set_reset = true;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -ETIMEDOUT);
    CHECK(!fail_set_reset && !set_commands && !writes && !waits && !formats);

    fail_set_cmd = true;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    CHECK(set_commands == 1 && !set_addresses && !writes && !waits && !formats);
    fail_set_cmd = false;
    fail_set_addr = true;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -ERANGE);
    CHECK(set_commands == 2 && set_addresses == 1 && !writes && !waits && !formats);
    CHECK(reg[0xa0] == 0x7c);
    fail_set_addr = false;

    /* A failed feature transfer must reach MTD without waiting or formatting. */
    reg[0xa0] = 0x7c;
    fail_write = 1;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -ETIMEDOUT);
    CHECK(writes == 1 && !waits && !formats && reg[0xa0] == 0x7c);
    wait_error = -EBUSY;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EBUSY);
    CHECK(waits == 1 && !formats);
    wait_error = 0;

    /* A late resume failure must also gate every entry point. */
    format_error = -EIO;
    FAILED(nand_read(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    FAILED(nand_read_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_write_oob(&mtd, 0, &ops), -EIO);
    ops.datbuf = buf;
    FAILED(nand_read_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_write_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_erase(&mtd, &erase), -EIO);
    FAILED(nand_is_bad(&mtd, 0), -EIO);
    FAILED(nand_mark_bad(&mtd, 0), -EIO);
    FAILED(nand_block_unmarkbad(&mtd, 0), -EIO);
    nand_sync(&mtd);
    CHECK(!io && !refs && !locks && !clocks && !busy);
    attempts = formats;
    format_error = 0;
    clock_error = -EAGAIN;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EAGAIN);
    CHECK(formats == attempts);
    clock_error = 0;
    CHECK(!nand_write(&mtd, 0, sizeof(buf), &len, buf));
    CHECK(io == 1 && formats == attempts + 1 && clocks == 1 && !refs && !locks && busy == 1);
    active = 1;
    CHECK(!nand_read(&mtd, 0, sizeof(buf), &len, buf));
    CHECK(io == 2 && formats == attempts + 1 && clocks == 1 && !refs && !locks && busy == 2);
    nandx_disable_clk(&nfc.clk);

    /* Preserve transport errors before decoding write protection or fail bits. */
    struct nand_ops op = {0};
    fail_poll = polls + 1;
    CHECK(nand_chip_write_page(&chip, &op, 1) == -EIO && !completed);
    fail_poll = polls + 1;
    CHECK(nand_chip_erase_block(&chip, &op, 1) == -EIO && !completed);
    /* -EINTR has both failure bits set if mistaken for a status byte. */
    poll_error = -EINTR;
    fail_poll = polls + 2;
    CHECK(nand_chip_write_page(&chip, &op, 1) == -EINTR && completed == 1);
    fail_poll = polls + 2;
    CHECK(nand_chip_erase_block(&chip, &op, 1) == -EINTR && completed == 2);
    poll_error = -EIO;
    reg[STATUS] = 0;
    CHECK(nand_chip_write_page(&chip, &op, 1) == -ENANDWP && completed == 2);
    reg[STATUS] = BIT(1) | BIT(3);
    CHECK(nand_chip_write_page(&chip, &op, 1) == -ENANDWRITE);
    reg[STATUS] = BIT(1) | BIT(2);
    CHECK(nand_chip_erase_block(&chip, &op, 1) == -ENANDERASE);
    reg[STATUS] = BIT(1);

    /* A0 protection comes off, B0 retains unrelated bits including BUF. */
    reg[0xa0] = 0xff;
    reg[0xb0] = 0xff;
    CHECK(nand_chip_spi_resume(&chip) == 0);
    CHECK(reg[0xa0] == 0x83 && reg[0xb0] == 0xef);
    reg[0xb0] = 0;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0);

    part.dev.id = 0x23b2ef;
    part.dev.id_len = 2;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0);
    part.dev.id_len = 3;
    CHECK(probe(&nand) == 0 && reg[0xb0] == 0x08);
    reg[0xb0] = 0x91;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0x89);
    writes = 0;
    CHECK(nand_chip_spi_resume(&chip) == 0 && writes == 0);

    /* Lose BUF after the individual bit checks, before final readback. */
    lose_buf = reads + 5;
    CHECK(nand_chip_spi_resume(&chip) == -EFAULT);
    fail_read = reads + 1;
    CHECK(nand_chip_spi_resume(&chip) == -EIO && writes == 0);
    reg[0xb0] = 0;
    fail_write = writes + 1;
    CHECK(nand_chip_spi_resume(&chip) == -ETIMEDOUT);
    fail_read = reads + 2;
    CHECK(nand_spi_set_config(&nand, 0xb0, BIT(3), true) == -EIO);
    return 0;
}
"""


def probe_setup(source):
    # Stop before strength selection. Resume runs in full below.
    section = source.split("struct nand_base *nand_init(", 1)[1]
    section = section.split("mask = GENMASK(dev->feature.strength", 1)[0]
    body = section[section.index("mask = GENMASK(dev->feature.protect"):]
    return f"""
static int probe(struct nand_base *nand)
{{
    struct device_spi *dev = device_to_spi(nand->dev);
    struct nand_spi state = {{0}}, *spi = &state;
    u8 mask;
    int ret = 0;
    {body.replace("goto err;", "return ret;")}
    return 0;
}}
"""


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
    core = linux / "drivers/mtd/nandx/core"
    source = (core / "nand/nand_spi.c").read_text()
    header = (core / "nand_device.h").read_text()
    pack = header[header.index("#define NAND_PACK_ID"):header.index("#define NAND_UNPACK_ID")]
    start = source.index("static int nand_spi_set_config")
    helpers = source[start:source.index("static int nand_spi_get_strength")]
    probe = probe_setup(source)
    base = (core / "nand_base.c").read_text()
    driver = (core.parent / "driver/kernel/driver.c").read_text()

    def function(text, signature):
        pos = text.index(signature)
        return text[pos:text.index("\n}", pos) + 2] + "\n"

    snfi = (core / "nfi/nfi_spi.c").read_text()
    transfer = function(snfi, "static int snfi_resume(")
    transfer += function(snfi, "static int snfi_read_bytes(")
    transfer += function(base, "static int nand_base_reset(")
    transfer += function(base, "static int nand_base_get_feature(")
    transfer += function(base, "static int nand_base_set_feature(")
    transfer += function(source, "static int nand_spi_read_status(")
    transfer += function(source, "static int nand_spi_wait_ready(")
    transfer += function(source, "static int nand_spi_reset(")
    transfer += function(source, "static int nand_spi_write_enable(")
    transfer += function(source, "static int nand_spi_get_feature(")
    transfer += function(source, "static int nand_spi_set_feature(")
    resume = function(source, "int nand_chip_spi_resume(")
    chip = (core / "nand_chip.c").read_text()
    operations = function(chip, "static int nand_chip_write_page(")
    operations += function(chip, "static int nand_chip_erase_block(")
    pm = function(driver, "static int nandx_runtime_resume(")
    start = driver.rindex("static ", 0, driver.index("nandx_get_device("))
    pm += driver[start:driver.index("#ifndef CONFIG_MTK_NAND_FPGA", start)]
    start = driver.index("static int nand_read(")
    callbacks = driver[start:driver.index("static struct mtd_info *mtd_info_create", start)]
    program = STUBS + pack + helpers + probe + transfer + resume + MTD + operations + pm + callbacks + CASES
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "nand"
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                       input=program, text=True, check=True)
        subprocess.run([exe], check=True)

    table = (core / "nand/device_spi.c").read_text()
    entry = re.search(
        r'NAND_DEVICE\("W25N04LWZEIG",\s*NAND_PACK_ID\((.*?)\),\s*(.*?),\s*&spi_cmds',
        table, re.S,
    )
    if not entry or [int(x, 0) for x in entry[1].split(",")] != [0xef, 0xb2, 0x23, 0, 0, 0, 0, 0]:
        raise SystemExit("Wrong or missing W25N04LWZEIG ID")
    geometry = [field.strip() for field in entry[2].split(",")]
    if geometry != "3 0 3 3 1 1 1 2048 KB(256) KB(4) 256 1".split():
        raise SystemExit("Wrong W25N04LWZEIG geometry")
    print("ok: NANDX reset, status, protection, Winbond buffer mode, geometry and MTD resume errors")


if __name__ == "__main__":
    main()
