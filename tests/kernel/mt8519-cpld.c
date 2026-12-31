// Host fixture for test-mt8519-cpld.py. Only the kernel services are simulated.
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef NDEBUG
#error "The CPLD regression harness requires assertions"
#endif

typedef uint8_t u8;
typedef int irqreturn_t;
typedef irqreturn_t (*irq_handler_t)(int, void *);
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define unlikely(x) (x)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define dev_dbg(d, fmt, ...) ((void)sizeof(printf(fmt, ##__VA_ARGS__)))
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define dev_err_ratelimited(...) (++errors)
#define dev_warn_ratelimited(...) (++warnings)
#define devm_kzalloc(d, size, flags) calloc(1, size)
#define dev_get_drvdata(d) ((d)->data)
#define gpiochip_get_data(g) ((g)->data)
#define irq_data_get_irq_chip_data(d) ((d)->gc)
#define i2c_check_functionality(adapter, mask) true
#define i2c_client_get_device_id(c) (&(c)->id)
#define i2c_set_clientdata(c, p) ((c)->dev.data = (p))
#define of_property_read_u32(node, key, out) (-EINVAL)
#define dev_name(d) "4-0008"
#define THIS_MODULE NULL
#define INIT_DELAYED_WORK(w, f) ((w)->fn = (f))
#define msecs_to_jiffies(ms) (ms)
#define system_wq NULL

enum { IRQ_TYPE_NONE, IRQ_TYPE_EDGE_RISING, IRQ_TYPE_EDGE_FALLING,
       IRQ_TYPE_EDGE_BOTH, IRQ_TYPE_LEVEL_HIGH, IRQ_TYPE_LEVEL_LOW = 8 };
enum { IRQ_HANDLED = 1, IRQF_ONESHOT = 2, IRQF_SHARED = 4 };
struct mutex { bool ready, held; };
struct timer_list { int unused; };
struct work_struct { int unused; };
struct delayed_work {
    struct work_struct work;
    void (*fn)(struct work_struct *);
    bool pending;
};
struct device {
    struct amzncpld_data *data;
    bool of_node, wakeup, awake;
};
struct i2c_device_id { int driver_data; };
struct i2c_client { struct device dev; struct i2c_device_id id; int irq; };
struct irq_data { struct gpio_chip *gc; unsigned int hwirq; };
struct irq_chip {
    const char *name;
    void (*irq_mask)(struct irq_data *);
    void (*irq_unmask)(struct irq_data *);
    void (*irq_bus_lock)(struct irq_data *);
    void (*irq_bus_sync_unlock)(struct irq_data *);
    int (*irq_set_type)(struct irq_data *, unsigned int);
};
struct irq_domain { unsigned int mapped, delivered; };
struct gpio_irq_chip {
    struct irq_chip *chip;
    struct irq_domain *domain;
    void (*handler)(void);
    int default_type;
    bool threaded;
};
struct gpio_chip {
    struct amzncpld_data *data;
    struct gpio_irq_chip irq;
    struct device *parent;
    void *owner;
    const char *label;
    int base, ngpio, can_sleep;
    int (*get_direction)(struct gpio_chip *, unsigned int);
    int (*direction_input)(struct gpio_chip *, unsigned int);
    int (*direction_output)(struct gpio_chip *, unsigned int, int);
    void (*set)(struct gpio_chip *, unsigned int, int);
    int (*get)(struct gpio_chip *, unsigned int);
};

enum fault { NONE, GPIO_ADD, ACTION_ADD, PARENT_REQUEST };
struct resource { void (*release)(void *); void *arg; };
static struct test_bus {
    enum fault fail;
    struct resource resources[3];
    unsigned int count;
    struct irq_domain domain;
    irq_handler_t parent;
    int wake_calls, stays, relaxes, queues, cancels;
    bool cancelled_pending;
} bus;
static int value, status, writes, errors, warnings, drains;

static void mutex_init(struct mutex *m) { m->ready = true; }
static void mutex_lock(struct mutex *m) { assert(m->ready && !m->held); m->held = true; }
static void mutex_unlock(struct mutex *m) { assert(m->held); m->held = false; }
static void handle_simple_irq(void) {}
static bool of_property_read_bool(bool node, const char *name)
{
    assert(!strcmp(name, "wakeup-source"));
    return node;
}

// device_wakeup_attach() rejects a second source on the same device.
static int device_init_wakeup(struct device *dev, bool on)
{
    bus.wake_calls++;
    if (on && dev->wakeup)
        return -EEXIST;
    dev->wakeup = on;
    return 0;
}

static void pm_stay_awake(struct device *dev)
{
    assert(dev->wakeup);
    dev->awake = true;
    bus.stays++;
}

static void pm_relax(struct device *dev)
{
    assert(dev->wakeup);
    dev->awake = false;
    bus.relaxes++;
}

static int i2c_smbus_read_byte_data(struct i2c_client *cl, int reg)
{
    if (reg == 0xf5) {
        assert(++drains <= 2);
        return status;
    }
    return value;
}

static int i2c_smbus_write_byte_data(struct i2c_client *cl, int reg, int v)
{
    assert(reg == 0xf4);
    writes++;
    value = v;
    return 0;
}

static int generic_handle_domain_irq_safe(struct irq_domain *domain, unsigned int line)
{
    assert(bus.count && domain == &bus.domain && line < 10);
    if (!(domain->mapped & BIT(line)))
        return -EINVAL;
    domain->delivered |= BIT(line);
    return 0;
}

static bool delayed_work_pending(struct delayed_work *work) { return work->pending; }
static bool mod_delayed_work(void *queue, struct delayed_work *work, int delay)
{
    bool pending = work->pending;
    assert(bus.parent && bus.count == 3 && work->fn && delay == 50);
    work->pending = true;
    bus.queues++;
    return pending;
}

static void usleep_range(int min, int max);
static void cancel_delayed_work_sync(struct delayed_work *work);
static int devm_gpiochip_add_data(struct device *, struct gpio_chip *, void *);
static int devm_add_action_or_reset(struct device *, void (*)(void *), void *);
static int devm_request_threaded_irq(struct device *, int, irq_handler_t,
                                     irq_handler_t, int, const char *, void *);

#include "driver.h"

static void manage(void (*release)(void *), void *arg)
{
    assert(bus.count < ARRAY_SIZE(bus.resources));
    bus.resources[bus.count++] = (struct resource){ release, arg };
}

static void remove_chip(void *arg)
{
    struct gpio_chip *gc = arg;
    assert(!bus.count && !bus.parent && !gc->data->work.pending);
    assert(bus.cancels == !!gc->irq.domain);
    gc->irq.domain = NULL;
}

static int devm_gpiochip_add_data(struct device *dev, struct gpio_chip *gc, void *arg)
{
    struct amzncpld_data *data = arg;
    assert(!bus.count && dev->data == data && gc->parent == dev);
    assert(data->irq_lock.ready && data->i2c_lock.ready && data->lock.ready);
    assert(data->work.fn == amzncpld_irq_work_func);
    assert(gc->ngpio == AMZ_CPLD_GPIO_NR && gc->base == -1 && gc->can_sleep);
    assert(!gc->irq.domain && !gc->irq.threaded);
    if (bus.fail == GPIO_ADD)
        return -ENOSPC;
    gc->data = data;
    if (data->client->irq) {
        assert(gc->irq.chip == &amzncpld_irq_chip && gc->irq.handler == handle_simple_irq);
        assert(gc->irq.default_type == IRQ_TYPE_NONE);
        gc->irq.domain = &bus.domain;
    } else {
        assert(!gc->irq.chip);
    }
    manage(remove_chip, gc);
    return 0;
}

static int devm_add_action_or_reset(struct device *dev, void (*action)(void *), void *arg)
{
    assert(bus.count == 1 && arg == dev->data && action == amzncpld_cancel_work);
    if (bus.fail == ACTION_ADD) {
        action(arg);
        return -ENOMEM;
    }
    manage(action, arg);
    return 0;
}

static void free_parent(void *arg)
{
    assert(bus.count == 2 && bus.parent && !bus.cancels);
    bus.parent = NULL;
}

static int devm_request_threaded_irq(struct device *dev, int irq, irq_handler_t primary,
                                     irq_handler_t thread, int flags, const char *name, void *arg)
{
    assert(bus.count == 2 && dev->data == arg && irq == dev->data->client->irq && irq);
    assert(!primary && thread == amzncpld_irq_handler && flags == (IRQF_ONESHOT | IRQF_SHARED));
    if (bus.fail == PARENT_REQUEST)
        return -EBUSY;
    bus.parent = thread;
    manage(free_parent, arg);
    return 0;
}

static void cancel_delayed_work_sync(struct delayed_work *work)
{
    struct amzncpld_data *data = container_of(work, struct amzncpld_data, work);
    assert(bus.count == 1 && !bus.parent && data->stopping);
    assert(data->gpio_chip.irq.domain == &bus.domain && !bus.cancels);
    bus.cancelled_pending = work->pending;
    work->pending = false;
    bus.cancels++;
}

// A held button keeps status asserted until teardown asks the worker to stop.
static void usleep_range(int min, int max)
{
    if (min == AMZ_CPLD_INTERRUPT_POLLING_INTERVAL_MS * 1000) {
        struct gpio_chip *gc = bus.resources[0].arg;
        gc->data->stopping = true;
    }
}

static void run_work(struct delayed_work *work)
{
    assert(work->pending && bus.parent);
    work->pending = false;
    drains = 0;
    work->fn(&work->work);
}

static void check_gpio(struct gpio_chip *gc)
{
    bool four_buttons = gc->data->model_id == CPLD45165;
    for (value = 0; value < 256; value++) {
        assert(gc->get_direction(gc, 9) == !(value & (four_buttons ? 16 : 4)));
        assert(gc->get_direction(gc, 7) == (four_buttons && !(value & 4)));
        assert(gc->get(gc, 9) == !!(value & 4));
    }
    writes = errors = 0;
    value = -EREMOTEIO;
    assert(gc->get_direction(gc, 9) == value);
    assert(gc->direction_output(gc, 9, 1) == value);
    assert(gc->direction_input(gc, 9) == value);
    assert(gc->get(gc, 4) == value);
    gc->set(gc, 9, 1);
    assert(errors == 1 && !writes && !gc->data->i2c_lock.held);
    value = 0x80;
    assert(!gc->direction_output(gc, 9, 1));
    assert(value == (four_buttons ? 0x98 : 0x8c));
}

// A failed read leaves the mask pending until the next bus sync.
static void check_external_mask(struct gpio_chip *gc)
{
    struct irq_data irq = { .gc = gc, .hwirq = AMZ_CPLD_GPIO_INT_STATUS };
    struct irq_chip *chip = gc->irq.chip;
    bool has_mask = gc->data->model_id == CPLD45575;

    writes = errors = 0;
    value = -EREMOTEIO;
    chip->irq_bus_lock(&irq);
    chip->irq_mask(&irq);
    chip->irq_bus_sync_unlock(&irq);
    assert(!writes && errors == has_mask);
    assert(gc->data->ext_irq_mask_pending == has_mask);

    value = 0x80;
    chip->irq_bus_lock(&irq);
    chip->irq_bus_sync_unlock(&irq);
    assert(!gc->data->ext_irq_mask_pending);
    assert(value == (has_mask ? 0xc0 : 0x80) && writes == has_mask);

    chip->irq_bus_lock(&irq);
    chip->irq_unmask(&irq);
    chip->irq_bus_sync_unlock(&irq);
    assert(value == 0x80 && writes == 2 * has_mask);
}

static void check_work(struct amzncpld_data *data)
{
    struct delayed_work *work = &data->work;
    assert(bus.queues == 1 && work->pending);
    // An empty boot status asks the privacy consumer to recheck the latch.
    status = warnings = 0;
    run_work(work);
    assert(data->undelivered_irqs == 1 && warnings == 1 && !bus.domain.delivered);
    bus.domain.mapped = BIT(AMZ_CPLD_GPIO_MUTE_STATE_L);
    amzncpld_handle_irqs(data, data->regs->mask_mute_state_delta);
    assert(bus.domain.delivered == bus.domain.mapped);
    assert(data->undelivered_irqs == 1);

    // A missing domain must never fall through to the default IRQ domain.
    data->gpio_chip.irq.domain = NULL;
    amzncpld_dispatch_irq(data, AMZ_CPLD_GPIO_MUTE_STATE_L);
    assert(data->undelivered_irqs == 2 && warnings == 2);
    data->gpio_chip.irq.domain = &bus.domain;
    data->undelivered_irqs = UINT_MAX;
    amzncpld_handle_irqs(data, data->regs->mask_ext_int);
    assert(data->undelivered_irqs == UINT_MAX && warnings > 2);
    assert(bus.domain.delivered == bus.domain.mapped);

    assert(bus.parent(data->client->irq, data) == IRQ_HANDLED);
    assert(data->dev->awake == data->wakeup_capable);
    assert(bus.stays == data->wakeup_capable);
    if (data->wakeup_capable)
        return; // Remove with the wake event and debounced work still pending.

    status = data->regs->mask_mute_int;
    bus.domain.mapped = BIT(AMZ_CPLD_GPIO_BTN_MUTE_L);
    bus.domain.delivered = 0;
    run_work(work);
    assert(drains == 2 && data->stopping && bus.domain.delivered == bus.domain.mapped);
}

static void check_probe(enum cpld_model model, bool wake, int irq, enum fault fail)
{
    struct i2c_client cl = { .dev.of_node = wake, .id.driver_data = model, .irq = irq };
    // Resources retained at probe return, before the bus unwinds the group.
    const struct { int ret; unsigned int resources; } expected[] = {
        [NONE] = { 0, irq ? 3 : 1 },
        [GPIO_ADD] = { -ENOSPC, 0 },
        [ACTION_ADD] = { -ENOMEM, 1 },
        [PARENT_REQUEST] = { -EBUSY, 2 },
    };
    bus = (struct test_bus){ .fail = fail };
    // i2c_device_probe() prepares the client before calling the driver.
    if (wake)
        assert(!device_init_wakeup(&cl.dev, true));
    int ret = amzncpld_probe(&cl);
    struct amzncpld_data *data = cl.dev.data;
    if (ret != expected[fail].ret) {
        fprintf(stderr, "probe model=%d wake=%d irq=%d fault=%d returned %d%s, expected %d"
                " (resources=%u parent=%d queues=%d)\n", model, wake, irq, fail, ret,
                ret == -EEXIST ? " (-EEXIST)" : "", expected[fail].ret,
                bus.count, !!bus.parent, bus.queues);
        exit(1);
    }
    assert(data->model_id == model && data->wakeup_capable == wake);
    assert(bus.wake_calls == wake && cl.dev.wakeup == wake);
    assert(bus.cancels == (fail == ACTION_ADD));
    assert(bus.count == expected[fail].resources);
    assert(!!bus.parent == (!fail && irq));
    assert(bus.queues == !!bus.parent);
    if (!fail) {
        check_gpio(&data->gpio_chip);
        if (irq) {
            check_external_mask(&data->gpio_chip);
            check_work(data);
        }
    }

    // Both failed probe and removal release the devres group in reverse order.
    while (bus.count) {
        struct resource r = bus.resources[--bus.count];
        r.release(r.arg);
    }
    assert(!bus.parent && !data->work.pending && !data->gpio_chip.irq.domain);
    assert(bus.cancels == (irq && fail != GPIO_ADD));
    assert(bus.cancelled_pending == (!fail && irq && wake));
    // Boot work and cancellation each relax a wake-capable client.
    int boot_work = !fail && irq;
    assert(!cl.dev.awake && bus.relaxes == (wake ? boot_work + bus.cancels : 0));
    assert(bus.wake_calls == wake && cl.dev.wakeup == wake);
    assert(!device_init_wakeup(&cl.dev, false) && !cl.dev.wakeup);
    free(data);
}

int main(void)
{
    for (int model = CPLD45575; model <= CPLD45165; model++) {
        for (int wake = 1; wake >= 0; wake--) {
            check_probe(model, wake, 117, NONE);
            check_probe(model, wake, 117, GPIO_ADD);
            check_probe(model, wake, 117, ACTION_ADD);
            check_probe(model, wake, 117, PARENT_REQUEST);
            check_probe(model, wake, 0, NONE);
        }
    }
    puts("CPLD: 20 probe/teardown cases, SMBus, privacy and child IRQ dispatch passed");
}
