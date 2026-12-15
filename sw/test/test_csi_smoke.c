// Copyright (c) 2026 Croc-CSI-SoC contributors.
// Licensed under the Apache License, Version 2.0, see LICENSE for details.
//
// M2A bare-metal smoke test for csi_accel (stub |I|+|Q| datapath):
// DEV_ID, CSR R/W, METRIC_OUT exactness, real IRQ20 delivery through the
// bootrom trap handler (pattern from test_interrupts.c), soft_rst flush.
// Prints "[UART] CSI_SMOKE: PASS" (via printf; the VIP adds the [UART]
// prefix on the log line) or "[UART] CSI_SMOKE: FAIL <code>" and returns
// the code (0 = pass). Auto-built by sw/Makefile (test/*.c wildcard).

#include <stdint.h>
#include "config.h"
#include "print.h"
#include "uart.h"
#include "util.h"

#define CSI_CTRL      (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x00))
#define CSI_STATUS    (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x04))
#define CSI_THRESH    (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x08))
#define CSI_IQ_IN     (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x0C))
#define CSI_METRIC    (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x10))
#define CSI_DEV_ID    (*(volatile uint32_t *)(CSI_BASE_ADDR + 0x14))

#define ST_FIFO_EMPTY (1u << 0)
#define ST_FIFO_FULL  (1u << 1)
#define ST_WAKE_PEND  (1u << 2)

#define CSI_DEV_ID_EXPECTED 0xC5100001u
#define CSI_THRESH_TEST     500u

static volatile int irq_fired = 0;

// Overrides the weak handler in crt0.S; reached via bootrom handler at
// mtvec 0x0200_0200 -> SRAM vector 0x1000_0008 (see test_interrupts.c).
void croc_interrupt_handler(uint32_t cause) {
    if (cause == IRQ_CSI_WAKE) {
        CSI_STATUS = ST_WAKE_PEND;  // W1C clear of wake_irq_pending
        irq_fired = 1;
    }
}

static uint32_t pack_iq(int32_t i, int32_t q) {
    return ((uint32_t)(uint16_t)i << 16) | (uint32_t)(uint16_t)q;
}

static int wait_metric(uint32_t expected) {
    for (volatile int t = 0; t < 100000; t++) {
        if (CSI_METRIC == expected) return 0;
    }
    return 1;
}

static int fail(int code) {
    printf("[UART] CSI_SMOKE: FAIL %d\n", code);
    uart_write_flush();
    return code;
}

int main() {
    uart_init();

    // 1. Device ID
    if (CSI_DEV_ID != CSI_DEV_ID_EXPECTED) return fail(1);

    // 2. THRESH + CTRL (en | irq_en), readback
    CSI_THRESH = CSI_THRESH_TEST;
    if (CSI_THRESH != CSI_THRESH_TEST) return fail(2);
    CSI_CTRL = 0x3;
    if (CSI_CTRL != 0x3u) return fail(3);

    // 3. Enable fast IRQ20 (mie bit 20) + global M-mode interrupts.
    set_interrupt_enable(1, IRQ_CSI_WAKE);
    set_global_irq_enable(1);

    // 4+5. Two below-threshold samples (incl. negatives), two above
    // (incl. 0x8000 edge). METRIC_OUT must equal exact |I|+|Q| each time;
    // processing is in-order, so poll for the expected sticky value.
    CSI_IQ_IN = pack_iq(-100, 50);                    // |I|+|Q| = 150
    if (wait_metric(150)) return fail(4);
    CSI_IQ_IN = pack_iq(200, -100);                   // 300
    if (wait_metric(300)) return fail(5);
    CSI_IQ_IN = pack_iq(1000, 1000);                  // 2000 > THRESH
    if (wait_metric(2000)) return fail(6);
    CSI_IQ_IN = pack_iq(-32768, 100);                 // 0x8000: |-32768|+100=32868
    if (wait_metric(32868)) return fail(7);

    // 6. IRQ20 must actually have fired and cleared the pending bit.
    for (volatile int t = 0; t < 100000 && !irq_fired; t++) {
    }
    if (!irq_fired) return fail(8);
    // The 0x8000 sample (32868) re-sets pending after the first trap; poll
    // (bounded) until the second trap's W1C actually clears it -- checking
    // immediately would race the trap entry.
    for (volatile int t = 0; t < 100000; t++) {
        if (!(CSI_STATUS & ST_WAKE_PEND)) break;
    }
    if (CSI_STATUS & ST_WAKE_PEND) return fail(9);
    set_interrupt_enable(0, IRQ_CSI_WAKE);
    set_global_irq_enable(0);

    // 7. soft_rst self-clears and flushes FIFO (en=0: pushes accumulate).
    CSI_CTRL = 0x0;
    CSI_IQ_IN = pack_iq(10, 20);
    CSI_IQ_IN = pack_iq(30, 40);
    if (CSI_STATUS & ST_FIFO_EMPTY) return fail(10);
    CSI_CTRL = 0x4;  // soft_rst
    if (CSI_CTRL != 0x0u) return fail(11);            // bit2 self-cleared
    if (!(CSI_STATUS & ST_FIFO_EMPTY)) return fail(12);
    if (CSI_METRIC != 0u) return fail(13);

    printf("[UART] CSI_SMOKE: PASS\n");
    uart_write_flush();
    return 0;
}
