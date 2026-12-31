#!/usr/bin/env python3
"""Check that the MT8519 AFE gets its buffers at its own DRAM address (patches 0234 and 0249).

The AFE reaches DRAM over the audio DSP's bus, which maps it at another base
than the CPU does, once the bus is told to. This checks the device tree carries
the two windows and the bus's configuration, that hw_params sets the window
before it programs translated addresses, and compiles both to check them: the
address the unit showed untranslated (UL9 at 0x429c0000), the values Amazon's
DSP driver writes, and a window that doesn't read back.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile


def function_body(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for end in range(brace, len(source)):
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
            if depth == 0:
                return source[start:end + 1]
    raise ValueError(f"unterminated function: {signature}")


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux").resolve()
    afe = (linux / "sound/soc/mediatek/mt8519/mt8519-afe-pcm.c").read_text()
    soc = (linux / "arch/arm/boot/dts/mediatek/mt8519.dtsi").read_text()

    node = soc[soc.index("adsp: adsp@10680000"):]
    node = node[:node.index("};")]
    regs = re.findall(r"<0 (0x[0-9a-f]+) 0 (0x[0-9a-f]+)>", re.search(r"reg = (.*?);", node, re.S).group(1))
    names = re.findall(r'"([^"]+)"', re.search(r"reg-names = (.*?);", node, re.S).group(1))
    window = dict(zip(names, (int(base, 16) for base, _ in regs)))
    if window.get("cpudram") != 0x40000000 or window.get("dspdram") != 0x50000000:
        raise SystemExit(f"The ADSP node's DRAM windows changed: {window}")

    node = soc[soc.index("afe: audio-controller@10610000"):]
    if "<0 0x1068f000 0 0x1000>" not in re.search(r"reg = (.*?);", node, re.S).group(1):
        raise SystemExit("The AFE node doesn't map the DSP bus's configuration (0x1068f000)")

    hw = afe[afe.index("static int mt8519_afe_fe_hw_params("):]
    hw = hw[:hw.index("\n}\n")]
    if "mt8519_afe_bus_range(afe," not in hw:
        raise SystemExit("hw_params must validate the entire AFE bus range before programming DMA")
    if not 0 <= hw.find("mt8519_afe_set_dram_window(afe)") < hw.find("mt8519_alloc_dmabuf("):
        raise SystemExit("hw_params must set the DSP bus's window before the buffer is programmed")
    if "mt8519_afe_read_dram_window(afe);" not in afe:
        raise SystemExit("The AFE doesn't read its DRAM window at probe")

    for expr in ("lower_32_bits(start)", "lower_32_bits(end)",
                 "upper_32_bits(start)", "upper_32_bits(end)"):
        assert expr in hw
    assert hw.index("mt8519_afe_bus_range(") < hw.index("lower_32_bits(start)")
    dts = linux / "arch/arm/boot/dts/mediatek"
    for child, parent in (("cannoli-hvt.dts", "cannoli-cheesecake.dtsi"),
                          ("cannoli-dvt-plastic.dts", "cannoli-cheesecake.dtsi"),
                          ("cannoli-cheesecake.dtsi", "mt8519-amzn.dtsi"),
                          ("mt8519-amzn.dtsi", "mt8519.dtsi")):
        text = (dts / child).read_text()
        assert f'#include "{parent}"' in text
        for body in re.findall(r"^&(?:afe|adsp)\s*\{([^}]*)}", text, re.M):
            assert not re.search(r"\breg(?:-names)?\s*=", body)

    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint64_t u64;
typedef unsigned int u32;
#define U32_MAX UINT32_MAX
#define DMA_BIT_MASK(n) ((1ULL<<(n))-1)
#define SZ_4K 4096
#define IS_ALIGNED(a,b) (!((a)%(b)))
#define dev_info(...) ((void)0)
struct device_node { int refs; };
struct resource { u64 start; };
static struct device_node node;
static int absent, missing, broken;
static u64 window[2] = {0x40000000,0x50000000};
#define of_find_compatible_node(...) (absent ? NULL : (++node.refs,&node))
#define of_node_put(np) (--(np)->refs)
static int of_property_match_string(struct device_node *n,const char *k,const char *v)
{
    int i = strcmp(v,"cpudram") != 0;
    assert(n==&node && !strcmp(k,"reg-names"));
    return missing==i+1 ? -EINVAL : i;
}
static int of_address_to_resource(struct device_node *n,int i,struct resource *res)
{
    assert(n==&node);
    if (broken==i+1) return -EIO;
    res->start=window[i];
    return 0;
}
typedef unsigned long long dma_addr_t;
typedef unsigned long long phys_addr_t;
#define __iomem
#define BIT(n) (1U << (n))
#define SZ_256M 0x10000000
#define dev_err(dev, ...) fprintf(stderr, __VA_ARGS__)
/* The bus's configuration page; the remap register keeps only bit 0. */
static unsigned char bus_page[0x1000];
static int stuck;
static void writel(u32 v, void *a)
{
    if (stuck)
        return;
    if ((unsigned char *)a == bus_page + 0x110)
        v &= 1;
    memcpy(a, &v, 4);
}
static u32 readl(void *a) { u32 v; memcpy(&v, a, 4); return v; }
struct device { int unused; };
struct mt8519_afe_private { phys_addr_t dram_cpu_base, dram_bus_base; void __iomem *dsp_bus; u32 afe_sram_phy_addr, afe_sram_size; };
struct mtk_base_afe { struct mt8519_afe_private *platform_priv; struct device *dev; };
''' + "\n".join(re.findall(r"^#define MT8519_DSP_\w+.*$", afe, re.M)) + "\n" \
      + function_body(afe, "static int mt8519_afe_bus_range(") + "\n" \
      + function_body(afe, "static int mt8519_afe_read_dram_window(") + "\n" \
      + function_body(afe, "static int mt8519_afe_set_dram_window(") + r'''
int main(void)
{
    struct device dev;
    struct mt8519_afe_private priv = { .afe_sram_phy_addr=0x10620000, .afe_sram_size=0x10000 };
    struct mtk_base_afe afe = { &priv, &dev };
    u32 v;

    u64 start, end;
    assert(mt8519_afe_read_dram_window(&afe)==-ENODEV);
    assert(mt8519_afe_set_dram_window(&afe)==-ENODEV);
    priv.dsp_bus=bus_page;
    absent=1; assert(mt8519_afe_read_dram_window(&afe)==-ENODEV);
    absent=0;
    for (int i=1;i<=2;i++) {
        missing=i; assert(mt8519_afe_read_dram_window(&afe)==-EINVAL);
        missing=0; broken=i; assert(mt8519_afe_read_dram_window(&afe)==-EIO);
        broken=0;
    }
    window[1]=0x50001000; assert(mt8519_afe_read_dram_window(&afe)==-EINVAL);
    window[1]=0x4fffffff; assert(mt8519_afe_read_dram_window(&afe)==-EINVAL);
    window[1]=0x40000000; assert(mt8519_afe_read_dram_window(&afe)==-EINVAL);
    window[1]=0x48000000; assert(!mt8519_afe_read_dram_window(&afe));
    assert(!mt8519_afe_set_dram_window(&afe) && readl(bus_page+0xa00)==0x8000);
    window[1]=0x50000000; assert(!mt8519_afe_read_dram_window(&afe) && !node.refs);
    /* Amazon's adsp_memory_remap_init(): remap on, EMI map 0. */
    memset(bus_page, 0xa5, sizeof(bus_page));
    assert(mt8519_afe_set_dram_window(&afe) == 0);
    memcpy(&v, bus_page + 0x110, 4);
    assert(v == 1);
    memcpy(&v, bus_page + 0xa00, 4);
    assert(v == 0);
    /* A window that doesn't take fails the stream. */
    stuck = 1;
    memset(bus_page, 0, sizeof(bus_page));
    assert(mt8519_afe_set_dram_window(&afe) == -EIO);
    stuck = 0;

#define range(a,n,s) mt8519_afe_bus_range(&afe,a,n,s,&start,&end)
    assert(!range(0x429c0000,4096,false) && start==0x529c0000 && end==0x529c0fff);
    assert(!range(0x40000000,1,false) && start==0x50000000);
    assert(!range(0x5fffffff,1,false) && start==0x6fffffff);
    assert(!range(0x10620000,65536,true) && start==0x10620000 && end==0x1062ffff);
    assert(range(0x10620000,65537,true)==-ERANGE);
    assert(range(0x10620000,1,false)==-EINVAL);
    assert(range(0x40000000,0,false)==-ERANGE);
    assert(!range(0xeffffff0,32,false) && start==0xfffffff0 && end==0x10000000fULL);
    assert(!range(0xf0000000,1,false) && start==0x100000000ULL);
    assert(!range(0x1efffffffULL,1,false) && end==DMA_BIT_MASK(33));
    assert(range(0x1efffffffULL,2,false)==-ERANGE);
    assert(range(0x1f0000000ULL,1,false)==-ERANGE);
    assert(range(UINT64_MAX,16,false)==-ERANGE);
    assert(range(0x40000000,UINT64_MAX,false)==-ERANGE);
    priv.dram_bus_base=0;
    assert(range(0x429c0000,4,false)==-EINVAL);
    assert(mt8519_afe_set_dram_window(&afe)==-ENODEV);
    puts("MT8519 AFE named mappings, remap readback, SRAM, 33-bit DMA bounds: PASS");
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="pinna-mt8519-afe-dram-") as tmp:
        source = Path(tmp) / "dram.c"
        executable = Path(tmp) / "dram"
        source.write_text(code)
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror",
                        str(source), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
