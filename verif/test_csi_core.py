"""Pytest wrappers for the standalone csi_accel_core cocotb suite.

Builds csi_accel_core+csi_datapath_stub once with Verilator (via the
cocotb runner), then runs each cocotb testcase in verif/csi_core_cocotb.py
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
        sources=[RTL_DIR / "csi_datapath_stub.sv",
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
    results_path = pathlib.Path(results) if results else None
    if results_path is None or not results_path.exists():
        # Fallback: search build dir for the default results file.
        candidates = sorted(BUILD_DIR.rglob("results.xml"))
        assert candidates, f"no results.xml produced for {testcase}"
        results_path = candidates[-1]
    root = ET.parse(results_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    tests = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    assert tests >= 1, f"{testcase}: no cocotb tests ran (see sim log)"
    assert failures == 0 and errors == 0, (
        f"{testcase}: cocotb failures={failures} errors={errors} "
        f"(results: {results_path})")


def test_reset_defaults_and_devid(runner):
    _run_case(runner, "reset_defaults_and_devid")


def test_csr_rw_and_partial_be(runner):
    _run_case(runner, "csr_rw_and_partial_be")


def test_stub_abs_values(runner):
    _run_case(runner, "stub_abs_values")


def test_fifo_full_wrap_and_drop(runner):
    _run_case(runner, "fifo_full_wrap_and_drop")


def test_threshold_irq_mask_and_w1c(runner):
    _run_case(runner, "threshold_irq_mask_and_w1c")


def test_soft_rst_flush_and_selfclear(runner):
    _run_case(runner, "soft_rst_flush_and_selfclear")
