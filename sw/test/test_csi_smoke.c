// Copyright (c) 2026 Croc-CSI-SoC contributors.
// Licensed under the Apache License, Version 2.0, see LICENSE for details.
//
// M2B bare-metal smoke test for csi_accel (full DSP pipeline):
// DEV_ID, CSR R/W, 32-sample window gating, real IRQ20 delivery through
// the bootrom trap handler (pattern from test_interrupts.c), soft_rst
// flush. Prints "[UART] CSI_SMOKE: PASS" (via printf; the VIP adds the
// [UART] prefix on the log line) or "[UART] CSI_SMOKE: FAIL <code>"
// (%x -- the bundled printf only supports %x) and returns the code
// (0 = pass). Auto-built by sw/Makefile (test/*.c wildcard).
//
// DSP contract (docs/arch_spec.md sec.11/12): METRIC_OUT is the W=32
// sliding-window variance of the IIR output (0 until 32 samples have
// been processed), NOT a per-sample |I|+|Q| magnitude. Stimulus below
// is verified against model/csi_fixed_golden.py: 31 constant samples
// keep metric at 0 (window not yet full); alternating-magnitude
// samples then drive the variance metric above THRESH=3 (first
// crossing at overall sample 35) and fire IRQ20.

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

static int fail(uint32_t code) {
    printf("[UART] CSI_SMOKE: FAIL %x\n", code);
    uart_write_flush();
    return (int)code;
}

// Push one sample without overflowing the 16-deep FIFO (the DSP drains
// at one sample per ~20-cycle pipeline latency, OBI pushes are faster).
static int push_paced(uint32_t iq_word) {
    for (volatile int t = 0; t < 100000; t++) {
        if (!(CSI_STATUS & ST_FIFO_FULL)) break;
        if (t == 99999) return 1;
    }
    CSI_IQ_IN = iq_word;
    return 0;
}

static int wait_empty(void) {
    for (volatile int t = 0; t < 100000; t++) {
        if (CSI_STATUS & ST_FIFO_EMPTY) return 0;
    }
    return 1;
}

static int wait_metric_above(uint32_t thresh) {
    for (volatile int t = 0; t < 200000; t++) {
        if (CSI_METRIC > thresh) return 0;
    }
    return 1;
}

static int wait_pending_clear(void) {
    for (volatile int t = 0; t < 200000; t++) {
        if (!(CSI_STATUS & ST_WAKE_PEND)) return 0;
    }
    return 1;
}

int main() {
    uart_init();

    // 1. Device ID
    if (CSI_DEV_ID != CSI_DEV_ID_EXPECTED) return fail(1);

    // 2. THRESH=3 (M1 frozen Q16.16 default) + CTRL (en | irq_en), readback
    CSI_THRESH = 3;
    if (CSI_THRESH != 3u) return fail(2);
    CSI_CTRL = 0x3;
    if (CSI_CTRL != 0x3u) return fail(3);

    // 3. Enable fast IRQ20 (mie bit 20) + global M-mode interrupts.
    set_interrupt_enable(1, IRQ_CSI_WAKE);
    set_global_irq_enable(1);

    // 4. 31 quiet/DC samples (< 32 window): metric must stay 0 (window
    //    gating) and no IRQ may fire. Constant (1000, 0) input settles the
    //    median/IIR to a constant, so even a processed window reads 0.
    for (int k = 0; k < 31; k++) {
        if (push_paced(pack_iq(1000, 0))) return fail(0x10u + (uint32_t)k);
        if (wait_empty()) return fail(0x20u + (uint32_t)k);
    }
    if (CSI_METRIC != 0u) return fail(4);
    if (irq_fired) return fail(5);
    if (CSI_STATUS & ST_WAKE_PEND) return fail(6);

    // 5. Alternating-magnitude sequence: (12000,0)/(0,0) -- magnitude
    //    itself alternates (sign-only alternation is constant-magnitude
    //    after CORDIC: only an onset step transient, which decays;
    //    magnitude alternation sustains the variance indefinitely). The
    //    golden model crosses metric>3 at overall sample 35 and reaches
    //    ~200 by sample 47; push 48 samples for margin.
    for (int k = 0; k < 48; k++) {
        uint32_t iq = (k % 2 == 0) ? pack_iq(12000, 0) : pack_iq(0, 0);
        if (push_paced(iq)) return fail(0x40u + (uint32_t)k);
        if (wait_empty()) return fail(0x60u + (uint32_t)k);
    }
    if (wait_metric_above(3)) return fail(7);
    for (volatile int t = 0; t < 200000 && !irq_fired; t++) {
    }
    if (!irq_fired) return fail(8);
    // Completions keep re-setting pending while the handler clears it;
    // after the last sample drains there are no new sets, so the bounded
    // poll observes the handler's final W1C clear (no trap-entry race).
    if (wait_empty()) return fail(9);
    if (wait_pending_clear()) return fail(10);
    if (CSI_STATUS & ST_WAKE_PEND) return fail(11);
    if (!(CSI_METRIC > 3u)) return fail(12);
    set_interrupt_enable(0, IRQ_CSI_WAKE);
    set_global_irq_enable(0);

    // 6. soft_rst self-clears and flushes FIFO (en=0: pushes accumulate).
    CSI_CTRL = 0x0;
    CSI_IQ_IN = pack_iq(10, 20);
    CSI_IQ_IN = pack_iq(30, 40);
    if (CSI_STATUS & ST_FIFO_EMPTY) return fail(13);
    CSI_CTRL = 0x4;  // soft_rst
    if (CSI_CTRL != 0x0u) return fail(14);  // bit2 self-cleared
    if (!(CSI_STATUS & ST_FIFO_EMPTY)) return fail(15);
    if (CSI_METRIC != 0u) return fail(16);

    printf("[UART] CSI_SMOKE: PASS\n");
    uart_write_flush();
    return 0;
}
