#!/usr/bin/env python3
"""Check that an amplifier fault interrupt can't crash the MT8519 sound card (patch 0238).

The machine driver's handler gave dev_info() the card as a struct device,
which panicked a C2N6L4 with the TAS2764. It also requested the interrupt
before its work queue existed, and never freed it. This compiles the driver's
interrupt path against stubs and raises faults at the awkward moments.

On your computer, after applying the kernel patches:
    python3 tests/kernel/test-mt8519-amp-irq.py [path/to/linux]
Requires cc. Does not access hardware.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def interrupt_path(source):
    """The work, the handler and the probe, with everything between them."""
    start = source.index("static void mendocino_woofer_irq_work(")
    probe = source.index("static int mendocino_irq_probe(", start)
    return source[start:source.index("\n}\n", probe) + 3]


HARNESS = r'''
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(cond, why) do { if (!(cond)) { fprintf(stderr, "%s\n", why); exit(1); } } while (0)

#define IS_ERR(p) ((unsigned long)(p) >= (unsigned long)-4095)
#define PTR_ERR(p) ((long)(p))
#define GPIOD_IN 0
#define IRQF_TRIGGER_FALLING 2
#define WQ_MEM_RECLAIM 8
#define KOBJ_CHANGE 2
#define AMP_IRQ 42

typedef int irqreturn_t;
#define IRQ_HANDLED 1

struct kobject { int unused; };
struct device { struct kobject kobj; };
struct gpio_desc { int unused; };
struct work_struct { void (*func)(struct work_struct *); bool pending; };
struct workqueue_struct { bool alive; };
struct snd_soc_card { const char *name; struct device *dev; void *drvdata; };
struct mt8519_mendocino_priv {
    struct snd_soc_card *card;
    struct workqueue_struct *woofer_wq;
    struct work_struct woofer_work;
    struct gpio_desc *woofer_irq_gpiopin;
    int woofer_irq;
    int woofer_irq_enabled;
};

static struct snd_soc_card mt8519_mendocino_card = { .name = "mt-snd-card" };
static struct device sound;
static struct gpio_desc amp_pin;
static struct workqueue_struct queue;

/* What the scenario asks of the stubs. */
static bool fault_at_request, no_memory_for_queue, no_irq, no_memory_for_action;

/* The interrupt line: no handler, or one with a disable depth. */
static irqreturn_t (*handler)(int irq, void *data);
static void *handler_data;
static int depth = 1;
static int events;

static void *snd_soc_card_get_drvdata(struct snd_soc_card *card)
{
    CHECK(card->drvdata, "the interrupt path used the card's data after it was freed");
    return card->drvdata;
}

static void dev_info(const void *dev, const char *fmt, ...)
{
    (void)fmt;
    CHECK(dev == &sound, "dev_info() got something that isn't the card's device");
}
#define dev_err dev_info
#define pr_err(...) ((void)0)

static int desc_to_gpio(struct gpio_desc *desc) { (void)desc; return 7; }
static int gpiod_to_irq(struct gpio_desc *desc) { (void)desc; return AMP_IRQ; }
static int gpiod_direction_input(struct gpio_desc *desc) { (void)desc; return 0; }
static int gpiod_set_debounce(struct gpio_desc *desc, unsigned int us)
{
    (void)desc; (void)us;
    return 0;
}
static struct gpio_desc *devm_gpiod_get(struct device *dev, const char *name, int flags)
{
    (void)flags;
    CHECK(dev == &sound && !strcmp(name, "woofer_irq"), "the wrong GPIO was requested");
    return &amp_pin;
}
static int device_property_read_u32(struct device *dev, const char *name, int *value)
{
    (void)dev; (void)name;
    *value = 512000;
    return 0;
}

static int kobject_uevent_env(struct kobject *kobj, int action, char *envp[])
{
    CHECK(kobj == &sound.kobj && action == KOBJ_CHANGE, "the event isn't the card's");
    CHECK(!strcmp(envp[0], "EVENT=DAC_FAULT_IRQ"), "the event isn't the amplifier fault");
    events++;
    return 0;
}

static void raise_fault(void)
{
    if (handler && depth == 0)
        handler(AMP_IRQ, handler_data);
}

static void disable_irq(int irq)
{
    CHECK(irq == AMP_IRQ && handler, "a freed interrupt was disabled");
    depth++;
}
#define disable_irq_nosync disable_irq

static void enable_irq(int irq)
{
    CHECK(irq == AMP_IRQ && handler, "a freed interrupt was enabled");
    CHECK(depth > 0, "the interrupt was enabled more often than disabled");
    depth--;
}

static int request_irq(int irq, irqreturn_t (*fn)(int, void *), unsigned long flags,
                       const char *name, void *data)
{
    (void)name;
    CHECK(irq == AMP_IRQ && flags == IRQF_TRIGGER_FALLING && !handler, "bad interrupt request");
    if (no_irq)
        return -EBUSY;
    handler = fn;
    handler_data = data;
    depth = 0;
    if (fault_at_request)
        raise_fault();
    return 0;
}

static const void *free_irq(int irq, void *data)
{
    CHECK(irq == AMP_IRQ && handler && data == handler_data, "the wrong interrupt was freed");
    handler = NULL;
    depth = 1;
    return NULL;
}

static struct workqueue_struct *alloc_workqueue(const char *name, int flags, int active)
{
    (void)name; (void)flags; (void)active;
    if (no_memory_for_queue)
        return NULL;
    queue.alive = true;
    return &queue;
}

#define INIT_WORK(work, fn) ((work)->func = (fn))

static bool queue_work(struct workqueue_struct *wq, struct work_struct *work)
{
    CHECK(wq && wq->alive && work->func, "work was queued before its queue was ready");
    work->pending = true;
    return true;
}

static void run_work(struct work_struct *work)
{
    if (work->pending) {
        work->pending = false;
        work->func(work);
    }
}

static void destroy_workqueue(struct workqueue_struct *wq)
{
    struct mt8519_mendocino_priv *priv = snd_soc_card_get_drvdata(&mt8519_mendocino_card);

    CHECK(wq && wq->alive, "a queue that doesn't exist was destroyed");
    run_work(&priv->woofer_work); /* drains */
    wq->alive = false;
}

/* The device's managed resources, released last in, first out. */
static void (*action)(void *);
static void *action_data;

static int devm_add_action_or_reset(struct device *dev, void (*fn)(void *), void *data)
{
    CHECK(dev == &sound && !action, "bad managed action");
    if (no_memory_for_action) {
        fn(data);
        return -ENOMEM;
    }
    action = fn;
    action_data = data;
    return 0;
}
'''

MAIN = r'''
static struct mt8519_mendocino_priv *priv;

static void unbind(void)
{
    if (action)
        action(action_data);
    action = NULL;
    free(priv);
    mt8519_mendocino_card.drvdata = NULL;
    CHECK(!handler, "the interrupt outlived the card");
    CHECK(!queue.alive, "the work queue outlived the card");
}

static void fault_is_reported(void)
{
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == 0, "the probe failed");

    /* The "Woofer Irq Handler" control is off, as it is after a boot. */
    raise_fault();
    CHECK(depth == 0 && events == 0, "a fault was handled with the control off");

    priv->woofer_irq_enabled = 1;
    for (int i = 1; i <= 2; i++) {
        raise_fault();
        CHECK(depth == 1, "the interrupt stayed enabled while its work was queued");
        run_work(&priv->woofer_work);
        CHECK(depth == 0 && events == i, "a fault wasn't reported, or the next one is lost");
    }
    unbind();
}

static void fault_at_once(void)
{
    priv->woofer_irq_enabled = 1;
    fault_at_request = true;
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == 0, "the probe failed");
    run_work(&priv->woofer_work);
    CHECK(events == 1, "the fault wasn't reported");
    unbind();
}

static void queue_fails(void)
{
    no_memory_for_queue = true;
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == -ENOMEM, "the probe hid the failure");
    CHECK(!handler, "the interrupt was requested without a work queue");
    unbind();
}

static void request_fails(void)
{
    no_irq = true;
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == -EBUSY, "the probe hid the failure");
    unbind();
}

static void action_fails(void)
{
    no_memory_for_action = true;
    mendocino_irq_probe(&mt8519_mendocino_card);
    unbind();
}

static void unbound(void)
{
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == 0, "the probe failed");
    unbind();
}

static void unbound_with_work_queued(void)
{
    priv->woofer_irq_enabled = 1;
    CHECK(mendocino_irq_probe(&mt8519_mendocino_card) == 0, "the probe failed");
    raise_fault();
    unbind();
}

static const struct { const char *name; void (*run)(void); } scenarios[] = {
    { "a fault is reported", fault_is_reported },
    { "a fault as soon as the interrupt is requested", fault_at_once },
    { "no memory for the work queue", queue_fails },
    { "the interrupt can't be requested", request_fails },
    { "no memory for the release action", action_fails },
    { "the driver is unbound", unbound },
    { "the driver is unbound with a fault queued", unbound_with_work_queued },
};

int main(int argc, char **argv)
{
    unsigned int n = sizeof(scenarios) / sizeof(scenarios[0]);

    if (argc < 2) {
        for (unsigned int i = 0; i < n; i++)
            puts(scenarios[i].name);
        return 0;
    }
    priv = calloc(1, sizeof(*priv));
    priv->card = &mt8519_mendocino_card;
    mt8519_mendocino_card.dev = &sound;
    mt8519_mendocino_card.drvdata = priv;
    for (unsigned int i = 0; i < n; i++) {
        if (!strcmp(argv[1], scenarios[i].name)) {
            scenarios[i].run();
            return 0;
        }
    }
    return 2;
}
'''


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux").resolve()
    machine = (linux / "sound/soc/mediatek/mt8519/mendocino.c").read_text()
    with tempfile.TemporaryDirectory(prefix="pinna-mt8519-amp-irq-") as tmp:
        source = Path(tmp) / "irq.c"
        executable = Path(tmp) / "irq"
        source.write_text(HARNESS + interrupt_path(machine) + MAIN)
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-Wno-unused-function", "-O0", str(source), "-o", str(executable)], check=True)
        names = subprocess.run([str(executable)], check=True, capture_output=True,
                               text=True).stdout.splitlines()
        failed = []
        for name in names:
            result = subprocess.run([str(executable), name], capture_output=True, text=True)
            if result.returncode != 0:
                failed.append(f"  {name}: {result.stderr.strip() or f'exit {result.returncode}'}")
        if failed:
            raise SystemExit("An amplifier fault interrupt can crash the kernel:\n" + "\n".join(failed))
    print(f"ok: the amplifier fault interrupt holds in {len(names)} scenarios")


if __name__ == "__main__":
    main()
