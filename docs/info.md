<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

This block decodes a distance-3 surface code, the error-correcting code used in Google's Willow quantum processor.
Each round of a surface-code memory experiment measures 8 stabilisers (4 of each basis) and reports which of them
changed ("detection events"). From the detection events of a whole shot, the decoder predicts whether the logical
qubit flipped.

The algorithm is exact minimum-weight matching on the decoding graph of one patch, computed as a trellis: the decoder
keeps the minimum path cost of 16 boundary states (32 slots with the logical parity) between rounds and updates them
one graph edge per clock. Path costs are 9-bit saturating integers.

Edge weights come from a lookup table per edge. Each edge of the decoded basis reads up to 6 detection events of the
other basis from the previous, current and next round, and the table returns a 6-bit weight. The tables are a
one-iteration belief-propagation pass over Google's published error model for patch `d3_at_q4_5`, X basis, with three
settings tuned on even-numbered shots only. This gives "correlated" matching (it uses Y-type errors that flip both
bases) in one pass. In software over all 18 Willow d=3 circuits, the same decoder scores 0.7587% logical error per
round on 6.3 million held-out shots, level with Google's correlated matcher (0.7597%). On this block's own circuit the
expected result is 0.6608% per round (119,427 wrong out of 350,000 held-out shots), fixed before fabrication so that a
measured chip can be checked against it.

The design is serial: 21 trellis steps per round, one per clock, plus handshaking, which comes to 22 to 23 clocks per
round through the pins. At the design clock of 33.3 MHz (30 ns) that is about 690 ns per round, inside Willow's 1.1 us
cycle. Timing analysis of the submitted layout gives a maximum clock of 44 MHz in the worst case (1.08 V, 125 C) and 70 MHz
at typical conditions (1.20 V, 25 C). The answer is ready at most 75 clocks (2.25 us at 33.3 MHz) after the
final round.

Inputs are registered once; `VALID` and `START` act on their rising edge, so a slow host may hold them high for any
number of clocks.

## Pin map

| Pin | Direction | Name | Meaning |
|---|---|---|---|
| ui[3:0] | in | DET0..DET3 | detection events of the decoded basis (X) for this round, stabilisers 0 to 3 |
| ui[7:4] | in | OTH0..OTH3 | detection events of the other basis (Z) for the same round |
| uio[0] | in | VALID | rising edge presents one round (only when READY is high) |
| uio[1] | in | EOS | held high with VALID on the final round of a shot |
| uio[2] | in | START | rising edge clears the decoder for a new shot |
| uio[7:3] | in | unused | tie low |
| uo[0] | out | OBS | predicted logical flip, valid when DONE is high |
| uo[1] | out | DONE | prediction for the current shot is ready |
| uo[2] | out | BUSY | decoder is working |
| uo[3] | out | READY | host may present the next round |
| uo[7:4] | out | 0 | always low |

All `uio` pins are inputs (`uio_oe` = 0). Bit order of the detection events follows Google's detector order for the
patch (see the repository's test vectors).

## How to test

With the Tiny Tapeout demo board (RP2350, MicroPython SDK):

```python
tt.shuttle.tt_um_shrey17_qec_d3.enable()
tt.uio_oe_pico.value = 0b00000111        # RP2350 drives uio[2:0]
tt.clock_project_PWM(33.3e6)            # design clock; any lower clock also works
tt.reset_project(True); tt.reset_project(False)
```

One shot:

1. Raise and lower `START` (uio[2]). `DONE` (uo[1]) goes low.
2. For each round: wait until `READY` (uo[3]) is high; write the round's byte to `ui_in` (bits 3:0 decoded basis,
   bits 7:4 other basis); raise `VALID` (uio[0]), with `EOS` (uio[1]) also high on the final round; then lower `VALID`.
3. Wait until `DONE` is high and read `OBS` (uo[0]).

The repository's test vectors (`test/vectors_heldout.txt`) list 210 held-out Willow shots as one line each:
run length, number of rounds, one hex byte per round in exactly the `ui_in` format, the expected `OBS`, and the true
outcome. A pass is `OBS` equal to the expected value on every shot. Because the host waits for `READY`, a slow
MicroPython host tests the decoder at the full project clock; raise the clock until answers start to differ to find
the chip's maximum frequency.

## External hardware

None beyond the demo board. A bench meter on the chip's core supply is optional, for the power measurement.
