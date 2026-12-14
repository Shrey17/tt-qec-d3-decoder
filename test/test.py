# SPDX-License-Identifier: Apache-2.0
"""Replays held-out Google Willow d=3 shots (patch d3_at_q4_5, X basis, odd shots only, never used for tuning)
through the Tiny Tapeout pins and checks every prediction against the C model's prediction stored in the vector file.

Host protocol, as the demo board's microcontroller would run it:
  1. rising edge on start (uio_in[2]) clears the decoder;
  2. for each round: wait for ready (uo_out[3]), put the 8 detection bits on ui_in and raise valid (uio_in[0]),
     with eos (uio_in[1]) on the final round, then lower valid;
  3. wait for done (uo_out[1]) and read obs (uo_out[0]).
Every clock the test also checks that uio_oe and uio_out are 0 and uo_out[7:4] is 0.

Environment variables: VECTORS (path, default vectors_heldout.txt), SHOT_STRIDE (keep every n-th shot, default 1),
MAX_SHOTS (default all). The gate-level run (GATES=yes) uses SHOT_STRIDE=5: 42 shots covering all 14 run lengths.
Works for RTL and gate-level simulation (only top-level pins are used)."""
import os, random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

HERE = os.path.dirname(os.path.abspath(__file__))


def load_vectors():
    path = os.environ.get("VECTORS", os.path.join(HERE, "vectors_heldout.txt"))
    shots = []
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            run, nl, hx, pred, obs = line.split()
            rounds = bytes.fromhex(hx)
            assert len(rounds) == int(nl)
            shots.append((int(run), rounds, int(pred), int(obs)))
    shots = shots[::max(1, int(os.environ.get("SHOT_STRIDE", "1")))]
    n = int(os.environ.get("MAX_SHOTS", "0"))
    return shots[:n] if n else shots


class Host:
    def __init__(self, dut):
        self.dut = dut
        self.clocks = 0

    async def tick(self):
        """Advance one clock. Inputs set before the call are sampled at the rising edge; outputs are read after it."""
        await FallingEdge(self.dut.clk)
        self.clocks += 1
        uo = int(self.dut.uo_out.value)
        assert int(self.dut.uio_oe.value) == 0, "uio_oe must stay 0 (all bidirectional pins are inputs)"
        assert int(self.dut.uio_out.value) == 0, "uio_out must stay 0"
        assert uo & 0xF0 == 0, f"unused outputs uo_out[7:4] must be 0, got {uo:#04x}"
        return uo

    async def wait_for(self, mask, limit):
        uo = int(self.dut.uo_out.value)
        n = 0
        while not uo & mask:
            assert n < limit, f"timed out after {limit} clocks waiting for uo_out mask {mask:#x}"
            uo = await self.tick()
            n += 1
        return uo, n

    async def decode(self, rounds, hold=lambda: 0, gap=lambda: 0):
        dut = self.dut
        dut.ui_in.value = 0
        dut.uio_in.value = 4                      # start
        await self.tick()
        for _ in range(hold()):
            await self.tick()
        dut.uio_in.value = 0
        uo = await self.tick()
        assert not uo & 2, "done must clear after start"
        for k, byte in enumerate(rounds):
            await self.wait_for(8, 200)           # ready
            dut.ui_in.value = byte
            dut.uio_in.value = 1 | (2 if k == len(rounds) - 1 else 0)
            await self.tick()
            for _ in range(hold()):
                await self.tick()
            dut.ui_in.value = 0
            dut.uio_in.value = 0
            await self.tick()
            for _ in range(gap()):
                await self.tick()
        uo, lat = await self.wait_for(2, 400)     # done
        return uo & 1, lat


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 30, unit="ns").start())   # 33.3 MHz, the clock_hz in info.yaml
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    host = Host(dut)
    await host.tick()
    uo = int(dut.uo_out.value)
    assert uo & 8, "ready must be high after reset"
    assert not uo & 6, "busy and done must be low after reset"
    return host


@cocotb.test()
async def test_heldout_replay(dut):
    """One-clock valid pulses, back to back: every prediction must equal the C model's."""
    host = await setup(dut)
    shots = load_vectors()
    mism = 0
    rounds_total = 0
    c0 = host.clocks
    for i, (run, rounds, pred, obs) in enumerate(shots):
        got, lat = await host.decode(rounds)
        rounds_total += len(rounds)
        if got != pred:
            mism += 1
            dut._log.error(f"shot {i} (run {run}, {len(rounds)} rounds): chip {got}, C model {pred}")
    cpr = (host.clocks - c0) / rounds_total
    wrong = sum(1 for (_, _, p, o) in shots if p != o)
    dut._log.info(f"{len(shots)} held-out shots, {rounds_total} rounds, {mism} mismatches with the C model; "
                  f"{host.clocks - c0} clocks ({cpr:.2f} per round including host handshakes); "
                  f"C model logical errors on these shots: {wrong}")
    assert mism == 0


@cocotb.test()
async def test_heldout_replay_slow_host(dut):
    """valid and start held high for 1 to 4 clocks with 0 to 3 idle clocks between rounds (a slow microcontroller)."""
    host = await setup(dut)
    rng = random.Random(2027)
    shots = load_vectors()[::5]
    mism = 0
    for i, (run, rounds, pred, obs) in enumerate(shots):
        got, lat = await host.decode(rounds, hold=lambda: rng.randrange(4), gap=lambda: rng.randrange(4))
        if got != pred:
            mism += 1
            dut._log.error(f"shot {i} (run {run}): chip {got}, C model {pred}")
    dut._log.info(f"slow host: {len(shots)} shots, {mism} mismatches")
    assert mism == 0


@cocotb.test()
async def test_restart_mid_shot(dut):
    """A start in the middle of a shot must abandon it; the next shot must still decode correctly."""
    host = await setup(dut)
    shots = load_vectors()
    run, rounds, pred, obs = max(shots[:40], key=lambda s: len(s[1]))
    dut.uio_in.value = 4
    await host.tick()
    dut.uio_in.value = 0
    await host.tick()
    for byte in rounds[: len(rounds) // 2]:          # half a shot, no eos
        await host.wait_for(8, 200)
        dut.ui_in.value = byte
        dut.uio_in.value = 1
        await host.tick()
        dut.ui_in.value = 0
        dut.uio_in.value = 0
        await host.tick()
    for s in shots[40:60]:
        got, _ = await host.decode(s[1])
        assert got == s[2], f"after an abandoned shot: chip {got}, C model {s[2]}"
