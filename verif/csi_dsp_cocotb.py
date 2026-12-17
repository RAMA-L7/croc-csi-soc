"""M2B cocotb streaming tests: all 2,000 golden vectors through
csi_accel_core at 0-LSB error, FIFO burst drain, soft_rst recovery.

Expected values come straight from verif/vectors/*.hex (metric + wake);
burst/soft-reset expectations are computed with the M1 golden model
(model/csi_fixed_golden.py) on the exact sample streams driven.
Run via verif/test_csi_dsp_vectors.py (pytest + cocotb runner).
"""

import pathlib
import sys

import inspect

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer


def _timer(ns):
    if "unit" in inspect.signature(Timer.__init__).parameters:
        return Timer(ns, unit="ns")
    return Timer(ns, units="ns")


def _clock(signal):
    if "unit" in inspect.signature(Clock.__init__).parameters:
        return Clock(signal, 10, unit="ns")
    return Clock(signal, 10, units="ns")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "model"))
from csi_fixed_golden import run_fixed  # noqa: E402

CTRL, STATUS, THRESH, IQ_IN, METRIC, DEV_ID = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14
VECTORS_DIR = pathlib.Path(__file__).resolve().parents[1] / "verif" / "vectors"
THRESH_DEFAULT = 3


def _load_hex(name):
    return [int(l, 16) for l in (VECTORS_DIR / name).read_text().splitlines()]


def _signed16(v):
    return v - 0x10000 if v & 0x8000 else v


IQ_WORDS = _load_hex("iq_in.hex")
SAMPLES = [(_signed16(w >> 16), _signed16(w & 0xFFFF)) for w in IQ_WORDS]
EXP_METRIC = _load_hex("expected_metric.hex")
EXP_WAKE = _load_hex("expected_wake.hex")


async def start_clock(dut):
    cocotb.start_soon(_clock(dut.clk_i).start())


async def reset(dut):
    dut.reg_req_i.value = 0
    dut.reg_we_i.value = 0
    dut.reg_addr_i.value = 0
    dut.reg_wdata_i.value = 0
    dut.reg_be_i.value = 0xF
    dut.rst_ni.value = 0
    await _timer(25)
    await RisingEdge(dut.clk_i)
    dut.rst_ni.value = 1
    await RisingEdge(dut.clk_i)


async def write_reg(dut, offset, value, be=0xF):
    dut.reg_addr_i.value = offset
    dut.reg_wdata_i.value = value
    dut.reg_be_i.value = be
    dut.reg_we_i.value = 1
    dut.reg_req_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.reg_req_i.value = 0
    dut.reg_we_i.value = 0
    await _timer(1)


async def read_reg(dut, offset):
    dut.reg_addr_i.value = offset
    dut.reg_wdata_i.value = 0
    dut.reg_be_i.value = 0xF
    dut.reg_we_i.value = 0
    dut.reg_req_i.value = 1
    await _timer(1)
    data = int(dut.reg_rdata_o.value)
    await RisingEdge(dut.clk_i)
    dut.reg_req_i.value = 0
    return data


async def cycles(dut, n):
    for _ in range(n):
        await RisingEdge(dut.clk_i)


def pack_iq(i, q):
    return ((i & 0xFFFF) << 16) | (q & 0xFFFF)


async def wait_fifo_empty(dut, max_tries=400):
    for _ in range(max_tries):
        if await read_reg(dut, STATUS) & 0b001:
            return
        await RisingEdge(dut.clk_i)
    raise AssertionError("FIFO never emptied")


async def push_and_settle(dut, i, q):
    """Push one sample, wait for the pop, then >20-cycle pipeline latency (19-cycle datapath + margin)
    so METRIC_OUT/STATUS reflect exactly this sample when checked."""
    await write_reg(dut, IQ_IN, pack_iq(i, q))
    await wait_fifo_empty(dut)
    await cycles(dut, 20)


@cocotb.test()
async def all_2000_vectors(dut):
    await start_clock(dut)
    await reset(dut)
    await write_reg(dut, THRESH, THRESH_DEFAULT)
    await write_reg(dut, CTRL, 0x3)  # en + irq_en
    seen_wake = False
    for idx, (i, q) in enumerate(SAMPLES):
        await push_and_settle(dut, i, q)
        metric = await read_reg(dut, METRIC)
        assert metric == EXP_METRIC[idx], (
            f"idx {idx}: METRIC_OUT={metric:#x} expected {EXP_METRIC[idx]:#x}")
        exp_wake = bool(EXP_WAKE[idx])
        assert (metric > THRESH_DEFAULT) == exp_wake, f"idx {idx} wake mismatch"
        seen_wake = seen_wake or exp_wake
        status = await read_reg(dut, STATUS)
        assert ((status >> 2) & 1) == (1 if seen_wake else 0), (
            f"idx {idx}: STATUS.wake_pending mismatch (status={status:#x})")
        assert int(dut.irq_o.value) == (1 if seen_wake else 0), f"idx {idx} irq_o"


@cocotb.test()
async def burst_fifo_drain(dut):
    await start_clock(dut)
    await reset(dut)
    samples = SAMPLES[1000:1032]  # walking[0:32]
    exp = run_fixed(samples, 0xFFFF_FFFF)["metric"]
    await write_reg(dut, THRESH, 0xFFFF_FFFF)
    # Burst-fill all 16 FIFO slots with en=0 (no drain), then enable.
    for (i, q) in samples[:16]:
        await write_reg(dut, IQ_IN, pack_iq(i, q))
    status = await read_reg(dut, STATUS)
    assert status & 0b010 and not (status & 0b001), "FIFO must be full"
    await write_reg(dut, CTRL, 0x1)
    await wait_fifo_empty(dut)  # burst drains completely
    for (i, q) in samples[16:]:
        await push_and_settle(dut, i, q)
    assert (await read_reg(dut, METRIC)) == exp[31]


@cocotb.test()
async def soft_rst_recovery(dut):
    await start_clock(dut)
    await reset(dut)
    samples = SAMPLES[1000:1048]  # walking[0:48]
    exp = run_fixed(samples, THRESH_DEFAULT)["metric"]
    await write_reg(dut, THRESH, THRESH_DEFAULT)
    await write_reg(dut, CTRL, 0x3)
    for idx in range(32):
        await push_and_settle(dut, *samples[idx])
    assert (await read_reg(dut, METRIC)) == exp[31]
    assert int(dut.irq_o.value) == 1
    # Mid-stream soft reset: pipeline/window state must fully flush.
    await write_reg(dut, CTRL, 0x4)
    await cycles(dut, 3)
    assert (await read_reg(dut, METRIC)) == 0
    status = await read_reg(dut, STATUS)
    assert status & 0b001 and not (status & 0b100)
    # Replay from clean state: metrics must reproduce the golden model
    # for a fresh stream (proves filter/window state was flushed).
    await write_reg(dut, CTRL, 0x3)
    for idx, (i, q) in enumerate(samples):
        await push_and_settle(dut, i, q)
        if idx >= 31:
            assert (await read_reg(dut, METRIC)) == exp[idx], f"replay idx {idx}"
    assert int(dut.irq_o.value) == 1
