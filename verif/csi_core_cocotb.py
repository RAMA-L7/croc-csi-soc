"""Standalone cocotb tests for csi_accel_core shell + M2B DSP pipeline.

Run via verif/test_csi_core.py (pytest wrappers, cocotb runner/Verilator)
and verif/test_csi_dsp_vectors.py for the full 2,000-vector suite.
Expected METRIC_OUT values are computed with the M1 golden model
(model/csi_fixed_golden.py) imported here -- the same values exported
in verif/vectors/expected_metric.hex for the vector streams.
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
DEV_ID_VALUE = 0xC510_0001
VECTORS_DIR = pathlib.Path(__file__).resolve().parents[1] / "verif" / "vectors"


def load_iq_vectors():
    samples = []
    for line in (VECTORS_DIR / "iq_in.hex").read_text().splitlines():
        w = int(line, 16)
        i = w >> 16
        q = w & 0xFFFF
        samples.append((i - 0x10000 if i & 0x8000 else i,
                        q - 0x10000 if q & 0x8000 else q))
    return samples


VECTORS = load_iq_vectors()
WALKING = VECTORS[1000:1048]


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


async def read_reg(dut, offset, be=0xF):
    dut.reg_addr_i.value = offset
    dut.reg_wdata_i.value = 0
    dut.reg_be_i.value = be
    dut.reg_we_i.value = 0
    dut.reg_req_i.value = 1
    await _timer(1)
    data = int(dut.reg_rdata_o.value)
    err = int(dut.reg_err_o.value)
    await RisingEdge(dut.clk_i)
    dut.reg_req_i.value = 0
    return data, err


def pack_iq(i, q):
    return ((i & 0xFFFF) << 16) | (q & 0xFFFF)


async def cycles(dut, n):
    for _ in range(n):
        await RisingEdge(dut.clk_i)


async def wait_fifo_empty(dut, max_tries=400):
    for _ in range(max_tries):
        status, _ = await read_reg(dut, STATUS)
        if status & 0b001:
            return
        await RisingEdge(dut.clk_i)
    raise AssertionError("FIFO never emptied")


async def push_paced(dut, i, q):
    """Push one sample without overflowing the 16-deep FIFO, then let the
    (20-cycle settle; 19-cycle datapath) fully complete it before returning."""
    await write_reg(dut, IQ_IN, pack_iq(i, q))
    await wait_fifo_empty(dut)
    await cycles(dut, 20)


@cocotb.test()
async def reset_defaults_and_devid(dut):
    await start_clock(dut)
    await reset(dut)
    assert int(dut.irq_o.value) == 0
    assert (await read_reg(dut, DEV_ID)) == (DEV_ID_VALUE, 0)
    assert (await read_reg(dut, CTRL)) == (0, 0)
    assert (await read_reg(dut, THRESH)) == (3, 0)
    assert (await read_reg(dut, METRIC)) == (0, 0)
    status, err = await read_reg(dut, STATUS)
    assert err == 0 and status == 0b001
    assert (await read_reg(dut, 0x18)) == (0, 1)
    assert (await read_reg(dut, 0x02)) == (0, 1)


@cocotb.test()
async def csr_rw_and_partial_be(dut):
    await start_clock(dut)
    await reset(dut)
    await write_reg(dut, THRESH, 0xDEAD_BEEF)
    assert (await read_reg(dut, THRESH)) == (0xDEAD_BEEF, 0)
    await write_reg(dut, CTRL, 0x1)
    assert (await read_reg(dut, CTRL)) == (1, 0)
    await write_reg(dut, THRESH, 0x0000_1234, be=0b0011)
    assert (await read_reg(dut, THRESH)) == (0xDEAD_BEEF, 0)
    dut.reg_addr_i.value = THRESH
    dut.reg_wdata_i.value = 0x9999
    dut.reg_be_i.value = 0b0011
    dut.reg_we_i.value = 1
    dut.reg_req_i.value = 1
    await _timer(1)
    assert int(dut.reg_err_o.value) == 1
    await RisingEdge(dut.clk_i)
    dut.reg_req_i.value = 0
    dut.reg_we_i.value = 0
    assert (await read_reg(dut, THRESH)) == (0xDEAD_BEEF, 0)


@cocotb.test()
async def dsp_pipeline_sanity(dut):
    await start_clock(dut)
    await reset(dut)
    await write_reg(dut, THRESH, 0xFFFF_FFFF)  # metric never wakes
    await write_reg(dut, CTRL, 0x1)
    samples = WALKING[:40]
    exp = run_fixed(samples, 0xFFFF_FFFF)["metric"]
    for idx, (i, q) in enumerate(samples):
        await push_paced(dut, i, q)
        assert (await read_reg(dut, METRIC)) == (exp[idx], 0), f"sample {idx}"
    assert int(dut.irq_o.value) == 0


@cocotb.test()
async def fifo_full_wrap_and_drop(dut):
    await start_clock(dut)
    await reset(dut)
    await write_reg(dut, THRESH, 0xFFFF_FFFF)
    samples = WALKING[:32]
    exp = run_fixed(samples, 0xFFFF_FFFF)["metric"]
    # en=0: fill all 16 entries (wr_ptr wraps), 17th push must drop.
    for (i, q) in samples[:16]:
        await write_reg(dut, IQ_IN, pack_iq(i, q))
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b010 and not (status & 0b001)
    await write_reg(dut, IQ_IN, pack_iq(30000, 30000))  # dropped (full)
    await write_reg(dut, CTRL, 0x1)  # drain
    await wait_fifo_empty(dut)
    for (i, q) in samples[16:]:
        await push_paced(dut, i, q)
    # Final metric equals golden model over the 32 accepted samples;
    # the dropped junk sample would have changed it.
    assert (await read_reg(dut, METRIC)) == (exp[31], 0)
    await cycles(dut, 20)
    assert (await read_reg(dut, METRIC)) == (exp[31], 0)


@cocotb.test()
async def threshold_irq_mask_and_w1c(dut):
    await start_clock(dut)
    await reset(dut)
    samples = WALKING[:48]
    exp = run_fixed(samples, 3)["metric"]
    await write_reg(dut, THRESH, 3)
    await write_reg(dut, CTRL, 0x1)  # en=1, irq_en=0 (masked)
    for idx in range(32):
        await push_paced(dut, *samples[idx])
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b100, "pending must latch even with irq_en=0"
    assert int(dut.irq_o.value) == 0, "irq_o must be masked by irq_en=0"
    await write_reg(dut, STATUS, 0b100)  # W1C clear
    status, _ = await read_reg(dut, STATUS)
    assert not (status & 0b100)
    await write_reg(dut, CTRL, 0x3)  # en + irq_en
    await push_paced(dut, *samples[32])
    assert (await read_reg(dut, METRIC)) == (exp[32], 0)
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b100 and int(dut.irq_o.value) == 1
    await write_reg(dut, STATUS, 0)  # zero write must not clear (W1C)
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b100
    await write_reg(dut, STATUS, 0b100)
    status, _ = await read_reg(dut, STATUS)
    assert not (status & 0b100) and int(dut.irq_o.value) == 0
    # Equal-to-threshold does not fire; strictly-above does.
    await write_reg(dut, THRESH, exp[33])
    await push_paced(dut, *samples[33])
    assert (await read_reg(dut, METRIC)) == (exp[33], 0)
    status, _ = await read_reg(dut, STATUS)
    assert not (status & 0b100), "metric == THRESH must not fire (strict >)"
    await push_paced(dut, *samples[34])
    assert (await read_reg(dut, METRIC)) == (exp[34], 0)
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b100 and int(dut.irq_o.value) == 1


@cocotb.test()
async def soft_rst_flush_and_selfclear(dut):
    await start_clock(dut)
    await reset(dut)
    samples = WALKING[:48]
    exp = run_fixed(samples, 123)["metric"]
    await write_reg(dut, THRESH, 123)
    await write_reg(dut, CTRL, 0x3)
    for idx in range(32):
        await push_paced(dut, *samples[idx])
    assert (await read_reg(dut, METRIC)) == (exp[31], 0)
    assert int(dut.irq_o.value) == 1  # pending & irq_en
    # Disable, accumulate FIFO contents without processing.
    await write_reg(dut, CTRL, 0x0)
    for (i, q) in samples[:3]:
        await write_reg(dut, IQ_IN, pack_iq(i, q))
    status, _ = await read_reg(dut, STATUS)
    assert not (status & 0b001)
    # Soft reset (with en+irq_en carried in the same write).
    await write_reg(dut, CTRL, 0x7)
    await cycles(dut, 3)
    assert (await read_reg(dut, CTRL)) == (0x3, 0)  # bit2 self-cleared
    status, _ = await read_reg(dut, STATUS)
    assert status & 0b001 and not (status & 0b100)
    assert (await read_reg(dut, METRIC)) == (0, 0)
    assert (await read_reg(dut, THRESH)) == (123, 0)  # preserved by design
    assert int(dut.irq_o.value) == 0
    # Pipeline restarts from clean state and reproduces golden metrics.
    for idx in range(32):
        await push_paced(dut, *samples[idx])
    assert (await read_reg(dut, METRIC)) == (exp[31], 0)
