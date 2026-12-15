// Copyright (c) 2026 Croc-CSI-SoC contributors.
// Licensed under the Apache License, Version 2.0, see LICENSE for details.
//
// M2B bare-metal DSP test: streams golden-vector slices through the real
// CORDIC->median->IIR->variance pipeline at bit-exact METRIC_OUT values.
// Phase 1: 48 empty samples (vectors[0:48], fresh state) -- metric stays
//   at the golden values (all zero after >>14 truncation), NO IRQ20.
// Phase 2: soft_rst, then 48 walking samples -- metric matches the M1
//   golden model run standalone on this slice (walk[31]=661, walk[47]=
//   816), and IRQ20 fires for real through the bootrom trap handler.
// Sample pacing: poll fifo_full before each push (16-deep FIFO drains at
// one sample per ~18-cycle pipeline latency), poll fifo_empty after.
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

static const uint32_t empty_iq[48] = {0x1FD6182Cu, 0x1FA21691u, 0x1DED185Du, 0x209E16EDu, 0x1EB417A4u, 0x1FA517C2u, 0x20AA16C8u, 0x1F90177Fu, 0x1F781784u, 0x1F3917B2u, 0x1DEF16E6u, 0x1F9216E7u, 0x1FD41777u, 0x1E771782u, 0x1F911643u, 0x215316F6u, 0x213D1880u, 0x208F1848u, 0x200E1603u, 0x1FF617ADu, 0x1FD31744u, 0x1F4F15E2u, 0x20B0178Bu, 0x1E281749u, 0x211818EBu, 0x1E2F18AEu, 0x1F291762u, 0x1F121748u, 0x1FA2162Bu, 0x1F9216D7u, 0x2077192Bu, 0x1EA2178Fu, 0x1F831754u, 0x202A17F8u, 0x1F36177Au, 0x2042165Cu, 0x1EB4193Fu, 0x1EFA17E9u, 0x2054156Au, 0x1FE51767u, 0x206A1800u, 0x230E15B6u, 0x1E0816B1u, 0x206A155Eu, 0x1F771894u, 0x214B182Au, 0x208F1721u, 0x1FCA1707u};
static const uint32_t empty_exp[48] = {0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u};
static const uint32_t walking_iq[48] = {0x2B6C1F2Au, 0x39A61D0Fu, 0x442A1FFDu, 0x481C2221u, 0x438A25BFu, 0x39BE25EFu, 0x2CE0232Au, 0x1E12225Du, 0x11A91F5Eu, 0x0EF31E82u, 0x0D65206Fu, 0x12EB2805u, 0x177132E2u, 0x17CE394Eu, 0x180039F4u, 0x13323537u, 0x100F293Du, 0x130E15D0u, 0x0F3507F4u, 0x11BDFE2Au, 0x13BAF9D5u, 0x115BFE08u, 0x0D0706F8u, 0x097B0D6Fu, 0x053D10D4u, 0x08901237u, 0x15600DBCu, 0x1DE30A7Au, 0x2F15045Bu, 0x3C50044Du, 0x410A0685u, 0x40820543u, 0x3840069Au, 0x2C4A05D1u, 0x252C0592u, 0x2112082Cu, 0x21630CB3u, 0x255116AFu, 0x2C4C22B3u, 0x34CE2F75u, 0x364D3C2Eu, 0x35BA3E1Bu, 0x2D8B38FEu, 0x2AA72ECCu, 0x255720E6u, 0x239419F9u, 0x1E491410u, 0x1AA3147Eu};
static const uint32_t walking_exp[48] = {0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000000u, 0x00000295u, 0x00000291u, 0x00000296u, 0x000002A1u, 0x000002A1u, 0x0000028Cu, 0x00000263u, 0x0000022Bu, 0x000001F1u, 0x000001CDu, 0x000001D4u, 0x00000204u, 0x0000024Bu, 0x0000029Eu, 0x000002E7u, 0x00000316u, 0x00000330u};

static volatile int irq_fired = 0;

void croc_interrupt_handler(uint32_t cause) {
    if (cause == IRQ_CSI_WAKE) {
        CSI_STATUS = ST_WAKE_PEND;  // W1C
        irq_fired = 1;
    }
}

static int fail(uint32_t code) {
    printf("[UART] CSI_DSP: FAIL %x\n", code);
    uart_write_flush();
    return (int)code;
}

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

static int wait_metric(uint32_t expected) {
    for (volatile int t = 0; t < 200000; t++) {
        if (CSI_METRIC == expected) return 0;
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
    if (CSI_DEV_ID != 0xC5100001u) return fail(1);
    CSI_THRESH = 3;
    if (CSI_THRESH != 3u) return fail(2);
    CSI_CTRL = 0x3;  // en | irq_en
    if (CSI_CTRL != 0x3u) return fail(3);
    set_interrupt_enable(1, IRQ_CSI_WAKE);
    set_global_irq_enable(1);

    // Phase 1: 48 empty samples, golden metrics (all zero), no IRQ.
    for (int k = 0; k < 48; k++) {
        if (push_paced(empty_iq[k])) return fail(0x10u + (uint32_t)k);
        if (wait_empty()) return fail(0x20u + (uint32_t)k);
    }
    if (wait_empty()) return fail(4);
    for (volatile int t = 0; t < 5000; t++) { }  // let last sample complete
    if (CSI_METRIC != empty_exp[47]) return fail(5);
    if (CSI_STATUS & ST_WAKE_PEND) return fail(6);
    if (irq_fired) return fail(7);

    // Soft reset: pipeline/window state must flush completely.
    CSI_CTRL = 0x4;
    if (CSI_CTRL != 0x0u) return fail(8);
    if (!(CSI_STATUS & ST_FIFO_EMPTY)) return fail(9);
    if (CSI_METRIC != 0u) return fail(10);
    CSI_CTRL = 0x3;
    if (CSI_CTRL != 0x3u) return fail(11);

    // Phase 2: 48 walking samples, standalone golden metrics, IRQ20 fires.
    for (int k = 0; k < 48; k++) {
        if (push_paced(walking_iq[k])) return fail(0x40u + (uint32_t)k);
        if (k >= 31) {
            if (wait_metric(walking_exp[k])) return fail(0x60u + (uint32_t)k);
        } else {
            if (wait_empty()) return fail(0x80u + (uint32_t)k);
        }
    }
    if (wait_metric(walking_exp[47])) return fail(12);
    for (volatile int t = 0; t < 200000 && !irq_fired; t++) { }
    if (!irq_fired) return fail(13);
    if (wait_pending_clear()) return fail(14);
    if (CSI_METRIC != walking_exp[47]) return fail(15);

    printf("[UART] CSI_DSP: PASS\n");
    uart_write_flush();
    return 0;
}
