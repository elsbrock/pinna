#!/usr/bin/env python3
"""Fault-inject the MT8519 AFE power, IRQ and publication paths on the host."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
folder = root / "sound/soc/mediatek/mt8519"
pcm = (folder / "mt8519-afe-pcm.c").read_text()
utils = (folder / "mt8519-afe-utils.c").read_text()


def part(start, end, text=pcm):
    a = text.index(start)
    return text[a:text.index(end, a)]


probe = part("static int mt8519_afe_pcm_dev_probe(", "static void mt8519_afe_pcm_dev_remove(")
steps = ["platform_get_irq(", "mt8519_afe_read_dram_window(", "mt8519_afe_init_audio_clk(",
         "IS_ERR(afe->regmap)", "afe->irqs[i].irq_data =", "afe->memif[i].data =",
         "platform_set_drvdata(", "mt8519_afe_power_up(", "mt8519_afe_init_registers(",
         "mt8519_afe_set_dram_window(", "mt8519_afe_handle_status(", "devm_request_irq(",
         "devm_snd_soc_register_component("]
for step in steps:
    if step not in probe:
        raise SystemExit(f"Missing AFE probe step: {step}")
offsets = [probe.index(step) for step in steps]
assert sorted(offsets) == offsets
shutdown = part("static void mt8519_afe_fe_shutdown(", "static int mt8519_afe_fe_hw_params(")
assert shutdown.index("WRITE_ONCE(") < shutdown.index("synchronize_irq(") < shutdown.index("mtk_afe_fe_shutdown(")

code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define BIT(n) (1U<<(n))
#define READ_ONCE(x) (x)
#define IRQ_HANDLED 1
#define dev_info(...) ((void)0)
typedef int irqreturn_t;
enum { AFE_IRQ_STATUS,AFE_IRQ_MASK,ASYS_IRQ_CLR,AFE_IRQ_MCU_CLR };
enum { MT8519_TOP_CG_A1SYS, MT8519_TOP_CG_A1SYS_HOPPING,
       MT8519_TOP_CG_AFE, MT8519_TOP_CG_AFE_CONN };
enum { MT8519_CLK_TOP_AUD_BUS, MT8519_CLK_TOP_AUD_26M, MT8519_CLK_FA1SYS };
#define AFE_IRQ_MCU_CLR_BITS 0x1fe
#define ASYS_IRQ_CLR_BITS 0xffff
#define MT8519_AFE_MEMIF_NUM 2
static const unsigned int aux_irqs[]={2};
struct snd_pcm_substream { void *runtime; bool running; };
struct mtk_base_irq_data {
    int irq_status_shift,irq_clr_shift,irq_clr_reg;
    int (*custom_handler)(int,void *);
};
struct mtk_base_afe_memif { int irq_usage; struct snd_pcm_substream *substream; };
struct mt8519_afe_private { int clocks[3],irq; };
struct mtk_base_afe {
    struct mt8519_afe_private *platform_priv;
    struct mtk_base_afe_memif memif[2];
    struct { const struct mtk_base_irq_data *irq_data; } irqs[3];
};
static struct mtk_base_afe *g_priv;
static unsigned regs[4];
static int periods,custom,fail,pm,usage,gates,clocks,registered,published,managed;
static int irq_result;
#define snd_pcm_running(s) ((s)->running)
#define snd_pcm_period_elapsed(s) (++periods)
static int callback(int irq, void *dev) { custom++; return 0; }
#define regmap_read(m,r,v) (fail==10 ? -EIO : (*(v)=regs[r],0))
#define regmap_write(m,r,v) (regs[r]=(v),fail==11 ? -EIO : 0)
#define pm_runtime_enable(d) (pm++)
#define pm_runtime_disable(d) (pm--)
#define pm_runtime_resume_and_get(d) (fail==1 ? -EIO : (++usage,0))
#define pm_runtime_put_sync(d) (usage--)
#define mt8519_afe_enable_clk(a,c) (fail==2+(c) ? -EIO : (clocks+=BIT(c),0))
#define mt8519_afe_disable_clk(a,c) (clocks-=BIT(c))
#define mt8519_afe_enable_top_cg(a,i) (gates++,fail==5+(i) ? -EIO : 0)
#define mt8519_afe_disable_top_cg(a,i) (gates--)
#define mt8519_afe_enable_main_gates(a) (fail==9 ? -EIO : 0)
#define mt8519_afe_disable_main_clk(a) (clocks-=7)
#define devm_add_action_or_reset(d,f,a) (managed=1,0)
#define platform_get_irq(p,i) irq_result
#define mt8519_afe_init_registers(a) (mt8519_afe_enable_probe_clk(a) ? -EIO : (clocks-=7,0))
#define mt8519_afe_set_dram_window(a) (fail==12 ? -EIO : 0)
#define devm_request_irq(d,i,h,fl,n,a) \
    (assert(pm && usage && gates==4 && clocks==1 && !published), \
     fail==13 ? -EBUSY : (++registered,h(i,a),0))
#define devm_snd_soc_register_component(...) \
    (assert(registered && g_priv),fail==14 ? -EIO : (++published,0))
#define mt8519_afe_init_debugfs(a) ((void)0)
'''
code += part("static struct snd_pcm_substream *mt8519_afe_stream_active", "static int spdif_in_irq_handler")
code += part("static int mt8519_afe_handle_status", "static int mt8519_afe_handle_etdm_force_on")
code += part("int mt8519_afe_enable_probe_clk(", "int mt8519_afe_enable_main_clk(", utils)
code += part("static const unsigned int mt8519_dapm_gates", "static int mt8519_afe_pcm_dev_probe")
code += '''
static int run(struct mtk_base_afe *afe)
{
    struct mt8519_afe_private *afe_priv = afe->platform_priv;
    int ret, irq_id;
'''
code += part("	irq_id = platform_get_irq(", "	res = platform_get_resource(", probe)
code += probe[probe.index("	ret = mt8519_afe_power_up("):]
code += r'''
int main(void)
{
    struct mt8519_afe_private priv={.clocks={0,1,2}};
    struct mtk_base_irq_data desc[]={{10,10,ASYS_IRQ_CLR,NULL},
        {18,2,AFE_IRQ_MCU_CLR,callback},{17,1,AFE_IRQ_MCU_CLR,callback}};
    struct mtk_base_afe afe={&priv,{{0,NULL},{1,NULL}},{{desc},{desc+1},{desc+2}}};
    struct snd_pcm_substream stream={0};
    regs[AFE_IRQ_STATUS]=regs[AFE_IRQ_MASK]=BIT(10)|BIT(18)|BIT(17);
    irq_result=-517;
    assert(run(&afe)==-517 && !pm && !registered);
    irq_result=72;
    for (fail=1;fail<=14;fail++) {
        assert(run(&afe)==(fail==13 ? -EBUSY : -EIO));
        assert(!published && registered==(fail==14));
        registered=0;
        if (managed) mt8519_afe_power_down(&afe);
        managed=0;
        assert(!pm && !usage && !clocks && !gates && !g_priv);
    }
    fail=periods=custom=0;
    assert(!mt8519_afe_handle_status(72,&afe,false) && !periods && !custom);
    assert(!run(&afe) && registered && published && !periods && custom==1);
    assert(regs[ASYS_IRQ_CLR]==BIT(10) && regs[AFE_IRQ_MCU_CLR]==(BIT(2)|BIT(1)));
    regs[AFE_IRQ_MASK] &= ~BIT(17);
    afe.memif[0].substream=afe.memif[1].substream=&stream;
    mt8519_afe_irq_handler(72,&afe);
    stream.runtime=&afe;
    mt8519_afe_irq_handler(72,&afe);
    assert(!periods && custom==1 && regs[AFE_IRQ_MCU_CLR]==BIT(2));
    stream.running=true;
    mt8519_afe_irq_handler(72,&afe);
    assert(periods==1 && custom==2);
    fail=10;
    mt8519_afe_irq_handler(72,&afe);
    assert(regs[ASYS_IRQ_CLR]==0xffff && regs[AFE_IRQ_MCU_CLR]==0x1fe);
    mt8519_afe_power_down(&afe);
    assert(!pm && !usage && !clocks && !gates && !g_priv);
    puts("MT8519 AFE deferred IRQ, clocks, PM, publication, stale and inactive IRQs: PASS");
}
'''
with tempfile.TemporaryDirectory(prefix="pinna-afe-irq-") as tmp:
    path = Path(tmp) / "afe.c"
    path.write_text(code)
    exe = path.with_suffix("")
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror",
                    str(path), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
