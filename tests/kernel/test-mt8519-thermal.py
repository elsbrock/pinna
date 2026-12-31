#!/usr/bin/env python3
"""Exercise thermal sampling, probe, suspend and resume against fault mocks.

On your computer, after applying the kernel patches:
    python3 tests/kernel/test-mt8519-thermal.py [path/to/linux/or/soc_temp.c]
Requires cc. Does not access hardware.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    source = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
    if source.is_dir():
        source /= "drivers/thermal/mediatek/soc_temp.c"
    text = source.read_text()

    def part(first, last):
        return text[text.index(first):text.index(last, text.index(first))]


    harness = r'''
#ifdef NDEBUG
#error "The thermal test requires assertions"
#endif
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64;
typedef unsigned int u32, pm_message_t;
typedef uint64_t resource_size_t;
#define U32_MAX UINT32_MAX
#define __iomem
#define BIT(i) (1U << (i))
#define max(x,y) ((x) > (y) ? (x) : (y))
#define IS_ALIGNED(x,y) (!((x) % (y)))
#define THERMINTST 0xf04
#define TEMP_AHBST 0xf18
#define TEMP_PROTTC 0xcc
#define TEMP_MONCTL0 0
#define EPROBE_DEFER 517
#define IS_ERR(x) ((intptr_t)(x) < 0)
#define PTR_ERR(x) ((int)(intptr_t)(x))
#define dev_err_probe(d,err,...) (err)
struct sensor_data { unsigned id; struct soc_thermal *soc_thermal; };
struct thermal_bank_cfg { int num_sensors, sensors[1], bank_offset; };
struct soc_thermal_data {
    int num_banks, num_sensors, msr[1];
    struct thermal_bank_cfg bank_data[2];
    struct sensor_data vir_sen_data, *sen_data;
};
struct soc_thermal_bank { int id; struct soc_thermal *mt; void *bank_base; };
struct soc_thermal {
    void *dev, *thermal_base;
    int irq, clk_peri_therm, clk_auxadc;
    bool ready, clocks_enabled;
    struct soc_thermal_data *conf;
    struct soc_thermal_bank banks[2];
};
struct platform_device { int dev; };
struct resource { resource_size_t start, end; };
struct device_node { struct resource range; int error; };
struct thermal_zone_device { struct sensor_data *data; };
static struct soc_thermal_data config = {
    .num_banks=2, .num_sensors=2, .bank_data={{1,{0},0},{1,{1},256}}
};
static struct soc_thermal mock_mt;
static struct sensor_data sensors[2];
static struct resource res_mock = {0, 4095};
static char regs[4096];
static int supplier, mapping, reset, irq, request, fail_clock, clocks, banks, zones, fail_zone;
static int reads, delays, valid_at, first, last, irq_count, lookups, actions;
static void (*cleanup[2])(void *);
#define thermal_zone_device_priv(t) ((t)->data)
#define mutex_init(l) ((void)0)
#define mutex_lock(l) ((void)0)
#define mutex_unlock(l) ((void)0)
#define udelay(v) ((void)0)
#define mdelay(v) ((void)0)
#define usleep_range(a,b) (++delays)
#define writel(v,p) assert(clocks == 3)
static u32 readl(void *addr) {
    assert(clocks == 3);
    if (addr == regs + TEMP_AHBST) return 0;
    assert(++reads <= 42);
    return reads >= valid_at ? last : first;
}
// Synthetic temperatures in millidegrees. No hardware calibration model.
#define raw_to_mcelsius(m,i,r) (((r) & 4095) == 4095 ? 200001 : (int)((r)&4095)-100)
#define of_device_get_match_data(d) (&config)
#define devm_kzalloc(d,n,g) ((n)==sizeof(sensors) ? (void *)sensors : (void *)&mock_mt)
#define devm_clk_get(d,name) (supplier ?: ((name)[0]=='a' ? 1 : 2))
#define platform_get_resource(...) (&res_mock)
#define devm_ioremap_resource(...) regs
#define resource_size(r) ((r)->end - (r)->start + 1)
static int of_address_to_resource(struct device_node *np, int index, struct resource *res)
{
    assert(index == 0);
    *res = np->range;
    return np->error;
}
#define soc_thermal_get_calibration_data(...) 0
#define thermal_map_suppliers(m) mapping
#define thermal_rst_init(d,m) reset
#define thermal_rst_trigger(m) assert(!reset)
static int platform_get_irq(struct platform_device *pdev, int index)
{
    assert(index == 0 && lookups == 0);
    lookups++;
    return irq;
}
static int clk_prepare_enable(int bit) {
    if (bit==fail_clock) return -EIO;
    assert(!(clocks & bit));
    clocks |= bit;
    return 0;
}
#define clk_disable_unprepare(c) do {assert(clocks & (c)); clocks ^= (c);} while(0)
#define devm_add_action_or_reset(d,f,m) (cleanup[actions++]=f,0)
#define platform_set_drvdata(d,m) assert((m)==&mock_mt)
#define platform_get_drvdata(d) (&mock_mt)
#define IRQF_TRIGGER_HIGH 4
static void irq_handler(void) {}
#define devm_request_irq(d,i,h,fl,n,m) \
    (assert(clocks==3 && (i)==55 && (h)==irq_handler && (fl)==4 && \
            (m)->banks[1].mt==&mock_mt), ++irq_count, request)
#define thermal_buffer_turn_on(m) assert(clocks==3)
#define thermal_buffer_turn_off(m) assert(clocks==3)
#define soc_thermal_init_bank(...) (++banks)
#define devm_thermal_of_zone_register(...) \
    ((struct thermal_zone_device *)(intptr_t)(++zones==fail_zone ? -EPROBE_DEFER : 1))
#define soc_thermal_debugfs(d) ((void)0)
#define disable_irq(i) assert((i)==55)
#define enable_irq(i) assert((i)==55 && mock_mt.ready)
'''
    harness += part("static int soc_thermal_sample(", "static const struct thermal_zone_device_ops")
    harness += part("static int thermal_resource(", "static int thermal_map_suppliers(")
    harness += part("static int thermal_enable_clocks(", "static struct platform_driver")
    harness += r'''
static void release(void) {
    while (actions) cleanup[--actions](&mock_mt);
    assert(!clocks && !mock_mt.ready);
    memset(&mock_mt,0,sizeof(mock_mt));
    banks=zones=irq_count=lookups=0;
}
static void check(int at, int initial, int final, int status, int expected, int count, int sleeps) {
    struct thermal_zone_device tz={&config.vir_sen_data};
    int temp=-999;
    reads=delays=0; valid_at=at; first=initial; last=final;
    assert(soc_thermal_read_temp(&tz,&temp)==status);
    assert(temp==expected && reads==count && delays==sleeps);
}
int main(void) {
    struct platform_device d={0};
    struct device_node node = { .range = {0, 7} };
    struct resource res;
    assert(thermal_resource(NULL, &res, 4) == -ENODEV);
    assert(!thermal_resource(&node, &res, 4));
    node.range.end = 6;
    assert(thermal_resource(&node, &res, 4) == -EINVAL);
    node.range = (struct resource){1, 8};
    assert(thermal_resource(&node, &res, 4) == -EINVAL);
    node.range = (struct resource){0, (u64)U32_MAX + 1};
    assert(thermal_resource(&node, &res, 4) == -EINVAL);
    node.error = -EPROBE_DEFER;
    assert(thermal_resource(&node, &res, 4) == -EPROBE_DEFER);

    irq=55;
    supplier=-EPROBE_DEFER;
    assert(soc_thermal_probe(&d)==supplier && !clocks);
    supplier=0;
    config.bank_data[1].bank_offset=4000;
    assert(soc_thermal_probe(&d)==-EINVAL && !banks && !clocks);
    config.bank_data[1].bank_offset=256;
    mapping = -ENOMEM;
    assert(soc_thermal_probe(&d) == mapping && !banks && !clocks);
    mapping = 0;
    reset=-EINVAL;
    assert(soc_thermal_probe(&d)==reset && !clocks);
    reset=0;
    irq = -EPROBE_DEFER;
    assert(soc_thermal_probe(&d) == irq && !irq_count && lookups == 1);
    lookups = 0;
    irq = -ENXIO;
    assert(soc_thermal_probe(&d) == irq && !irq_count && lookups == 1);
    lookups = 0;
    irq=55;
    for (fail_clock=1;fail_clock<=2;fail_clock++) {
        assert(soc_thermal_probe(&d)==-EIO && !clocks && !irq_count);
        assert(lookups == 1);
        lookups = 0;
    }
    fail_clock=0;
    request=-EBUSY;
    assert(soc_thermal_probe(&d)==request && irq_count==1 && !banks);
    release();
    request=0;
    for (fail_zone=1;fail_zone<=3;fail_zone++) {
        assert(soc_thermal_probe(&d)==-EPROBE_DEFER && zones==fail_zone);
        release();
    }
    assert(!soc_thermal_probe(&d) && irq_count==1 && banks==2 && zones==3);
    assert(lookups == 1);
    check(2, BIT(15)+250, BIT(15)+200, 0, 150, 2, 0);
    check(2, BIT(15)+200, BIT(15)+250, 0, 150, 2, 0);
    check(1, 0, BIT(15)+4095, -EAGAIN, -999, 1, 0);
    check(99,0,0,-EAGAIN,-999,21,20);
    check(99,567,0,-EAGAIN,-999,21,20);
    check(21,0,0x8000+100,0,0,22,20);
    check(2,0x8000+200,1,-EAGAIN,-999,22,20);
    check(1,0,0x8000+90,0,-10,2,0);
    // An individual zone must not return a cached sample from soc_max.
    struct thermal_zone_device zone = {&sensors[1]};
    int temp = -999;
    reads = 0;
    last = BIT(15) + 170;
    assert(!soc_thermal_read_temp(&zone, &temp) && temp == 70 && reads == 1);
    assert(!soc_thermal_suspend(&d,0) && !clocks);
    check(1, 0, BIT(15)+100, -EAGAIN, -999, 0, 0);
    fail_clock=2;
    assert(soc_thermal_resume(&d)==-EIO && !clocks && !mock_mt.ready);
    check(1, 0, BIT(15)+100, -EAGAIN, -999, 0, 0);
    fail_clock=0;
    assert(!soc_thermal_resume(&d) && mock_mt.ready);
    check(1, 0, BIT(15)+120, 0, 20, 2, 0);
    release();
    puts("MT8519 thermal sampling, suppliers, IRQ, bank, zones and PM: PASS");
}
'''
    with tempfile.TemporaryDirectory(prefix="pinna-thermal-test-") as temporary:
        folder = Path(temporary)
        test = folder / "thermal.c"
        test.write_text(harness)
        executable = folder / "thermal-test"
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-Werror", str(test), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True, timeout=5)


if __name__ == "__main__":
    main()
