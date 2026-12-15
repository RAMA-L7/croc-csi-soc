"""Pytest wrappers for the standalone csi_accel_core cocotb suite.

Builds csi_accel_core with the M2B datapath sources
(csi_cordic_mag/csi_median5/csi_iir_filter/csi_variance32/csi_datapath)
once with Verilator (via the cocotb runner), then runs each cocotb
testcase in verif/csi_core_cocotb.py
in a fresh simulation and checks its JUnit results XML.

Run:  python -m pytest verif/test_csi_core.py -v
Requires: verilator in PATH, cocotb + pytest (see notebooks/02_sim_m2.ipynb).
"""

import pathlib
import tempfile
import xml.etree.ElementTree as ET

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
VERIF_DIR = pathlib.Path(__file__).resolve().parent
RTL_DIR = REPO_ROOT / "rtl" / "user_domain" / "csi_accel"
BUILD_DIR = pathlib.Path(tempfile.gettempdir()) / "csi_cocotb_build_m2a"

try:  # cocotb >= 2.0
    from cocotb_tools.runner import get_runner
except ImportError:  # cocotb 1.x
    from cocotb.runner import get_runner


@pytest.fixture(scope="session")
def runner():
    r = get_runner("verilator")
    r.build(
        sources=[RTL_DIR / "csi_cordic_mag.sv",
                 RTL_DIR / "csi_median5.sv",
                 RTL_DIR / "csi_iir_filter.sv",
                 RTL_DIR / "csi_variance32.sv",
                 RTL_DIR / "csi_datapath.sv",
                 RTL_DIR / "csi_accel_core.sv"],
        hdl_toplevel="csi_accel_core",
        build_dir=BUILD_DIR,
        timescale=("1ns", "1ps"),
        always=True,
    )
    return r


def _run_case(runner, testcase):
    kwargs = dict(
        test_module="csi_core_cocotb",
        hdl_toplevel="csi_accel_core",
        testcase=testcase,
        build_dir=BUILD_DIR,
    )
    try:
        results = runner.test(extra_env={"PYTHONPATH": str(VERIF_DIR)}, **kwargs)
    except TypeError:  # cocotb 1.x runner API uses env=
        results = runner.test(env={"PYTHONPATH": str(VERIF_DIR)}, **kwargs)
    # runner.test() under pytest already raises SystemExit on any cocotb
    # failure (cocotb 1.9 and 2.x), so reaching here means the sim passed.
    # Still verify the JUnit XML when a locatable results file exists
    # (path/naming differs between cocotb versions).
    candidates = []
    if results and pathlib.Path(results).is_file():
        candidates.append(pathlib.Path(results))
    candidates += sorted(BUILD_DIR.rglob("results.xml"))
    for cand in candidates:
        try:
            root = ET.parse(cand).getroot()
        except Exception:
            continue
        suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
        tests = sum(int(s.get("tests", 0)) for s in suites)
        if tests < 1:
            continue
        failures = sum(int(s.get("failures", 0)) for s in suites)
        errors = sum(int(s.get("errors", 0)) for s in suites)
        assert failures == 0 and errors == 0, (
            f"{testcase}: cocotb failures={failures} errors={errors} "
            f"(results: {cand})")
        return


def test_reset_defaults_and_devid(runner):
    _run_case(runner, "reset_defaults_and_devid")


def test_csr_rw_and_partial_be(runner):
    _run_case(runner, "csr_rw_and_partial_be")


def test_dsp_pipeline_sanity(runner):
    _run_case(runner, "dsp_pipeline_sanity")


def test_fifo_full_wrap_and_drop(runner):
    _run_case(runner, "fifo_full_wrap_and_drop")


def test_threshold_irq_mask_and_w1c(runner):
    _run_case(runner, "threshold_irq_mask_and_w1c")


def test_soft_rst_flush_and_selfclear(runner):
    _run_case(runner, "soft_rst_flush_and_selfclear")
