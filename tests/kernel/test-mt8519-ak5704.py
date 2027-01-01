#!/usr/bin/env python3
"""Inject failed clock writes into the patched AK5704 hw_params on the host."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
codecs = linux / "sound/soc/codecs"
source = (codecs / "ak5704.c").read_text()
table = source.index("static int mcktab[]")
start = source.index("static int ak5704_set_pllblock(")
params = source.index("static int ak5704_hw_params(", start)
code = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include "ak5704.h"
typedef uint8_t u8;
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define akdbgprt(...) ((void)0)
#define pr_err(...) ((void)0)
#define msleep(ms) ((void)0)
#define params_rate(p) ((p)->rate)
#define snd_soc_component_get_drvdata(c) (&(c)->priv)
struct ak5704_priv { int fs, pllMode, bickFreq, tmdMode, mclkFreq, cmMode; };
struct snd_soc_component { struct ak5704_priv priv; };
struct snd_soc_dai { struct snd_soc_component *component; };
struct snd_pcm_hw_params { int rate; };
struct snd_pcm_substream;
static int writes, fail, changed;
static unsigned int regs[256];

static int snd_soc_component_update_bits(struct snd_soc_component *c,
                                         unsigned int reg, unsigned int mask,
                                         unsigned int val)
{
    if (++writes == fail)
        return -EREMOTEIO;
    regs[reg] = (regs[reg] & ~mask) | (val & mask);
    return changed;
}
"""
code += source[table:source.index("};", table) + 2] + "\n"
code += source[start:source.index("\n};", params) + 3]
code += r"""
static void check_mode(int mode, int mclk, int expected)
{
    struct snd_soc_component c = { .priv = { .pllMode = mode, .mclkFreq = mclk } };
    struct snd_soc_dai dai = { &c };
    struct snd_pcm_hw_params params = { 96000 };

    for (changed = 0; changed <= 1; changed++) {
        fail = writes = 0;
        assert(ak5704_hw_params(NULL, &params, &dai) == 0);
        assert(writes == expected && regs[0x08] == 13);
        if (mode) {
            assert(regs[0x0b] == (mode == 1 || mclk == 1 ? 0x13 : 0x27));
            assert(regs[0x0d] == 0x63 && regs[0x09] == (mode == 1 ? 2 : 0));
        }
        for (fail = 1; fail <= expected; fail++) {
            writes = 0;
            assert(ak5704_hw_params(NULL, &params, &dai) == -EREMOTEIO);
            assert(writes == fail);
        }
    }
}

int main(void)
{
    struct snd_soc_component c = { .priv = { .pllMode = 2, .mclkFreq = -1 } };
    struct snd_soc_dai dai = { &c };
    struct snd_pcm_hw_params params = { 96000 };
    check_mode(2, 3, 11);
    check_mode(2, 1, 11);
    check_mode(1, 0, 10);
    check_mode(0, 0, 1);
    fail = writes = 0;
    assert(ak5704_hw_params(NULL, &params, &dai) == -EINVAL && writes == 1);
    puts("AK5704 sample rate, PLL setup and register errors: PASS");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "clock"
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror",
                    "-I", codecs, "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True, cwd=tmp)
