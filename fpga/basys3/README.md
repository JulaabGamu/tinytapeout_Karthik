# Basys 3 test harness (removable)

Runs the real tile RTL (`../../src/*.v`, read-only) on a Digilent Basys 3 at the tile's 10 MHz clock.
Nothing outside `fpga/` depends on this folder. To remove it: `git rm -r fpga`.

```
PC ──USB-UART──> bridge.v ──pins (ui_in, uio[3:1], uio[0])──> tt_um_julaabgamu_rsa
                                                               │
                         LEDs / 7-seg <── uo_out, uio_out[6:5] ┘
```

| file | what |
|---|---|
| `basys3_top.v` | board top: 100 → 10 MHz MMCM, reset, manual/UART mode mux, LEDs, 7-seg |
| `bridge.v` | UART (115200 8N1) → the tile's write/read pin protocol |
| `basys3.xdc` | Basys 3 pin map |
| `build.tcl` | Vivado batch build → `build/basys3_rsa.bit` |
| `replay.py` | PC script: replays `model/vectors/*.csv` and checks every register |
| `sim/` | cocotb check of bridge + tile on a Mac/Linux, no board needed (`cd sim && make -B`) |

## 1. Build the bitstream (Windows, Vivado)

Free Vivado (ML Standard) supports the Basys 3's chip (xc7a35t). Open the **Vivado Tcl Shell** from the Start menu:

```
cd C:/path/to/tinytapeout_Karthik/fpga/basys3
vivado -mode batch -source build.tcl
```

Use forward slashes in the path. It takes a few minutes. The last line should read
`==== done: build/basys3_rsa.bit (RSA_ADAPTIVE=0, worst setup slack X ns) ====` with a positive slack.

## 2. Load it onto the board

1. Plug in the micro-USB cable and turn on the power switch.
2. In Vivado, choose **Open Hardware Manager → Open Target → Auto Connect → Program Device**, then pick `build/basys3_rsa.bit`.

## 3. Quick check, no PC script (manual mode)

1. Flip **sw15 up** (manual mode; led15 lights up). Press and release **btnC** (reset).
2. Address 7: **sw10, sw9, sw8 up**. The display shows `7  A5` and LEDs 7..0 show `10100101`. The chip is alive.
3. Write lag = 20:
   - Set the address to 3 (sw9, sw8 up, sw10 down).
   - Set the data to 20 = `00010100` (sw4 and sw2 up, the rest of sw7..0 down).
   - Press **btnU** once.
4. Read it back: set the address to 6 (sw10, sw9 up, sw8 down). The display shows `6  14`, because 0x14 = 20 is the lag in use.

## 4. Full check (UART mode)

1. Flip **sw15 down** (UART mode).
2. On Windows, install Python 3, then run `pip install pyserial`.
3. Find the COM port: **Device Manager → Ports (COM & LPT) → USB Serial Port (COMx)**. The Basys 3 can show 2 ports; if one doesn't answer, try the other.

```
cd C:\path\to\tinytapeout_Karthik\fpga\basys3
python replay.py COM5
```

Expected output, one line per scenario and about 1,650 writes each:

```
fast_breathing    1642 writes     0 mismatches  (...)
lag0              1642 writes     0 mismatches
lag31             1642 writes     0 mismatches
noisy_empty       1659 writes     0 mismatches
nominal           1642 writes     0 mismatches
PASS: board matches the golden model
```

That is the same check `test/test.py` does in simulation, now on real hardware. Each write waits for its reply, so speed is
limited by USB latency, roughly 30 s per scenario. To make it faster, set **Device Manager → USB Serial Port → Port
Settings → Advanced → Latency Timer** to 1 ms.

If the script times out, check that sw15 is down, the bitstream is loaded, and you have the right COM port.

## Notes

- The UART also lights led14 when data arrives. led8 = BREATH_TICK and led9 = the empty-window status.
- `vivado -mode batch -source build.tcl -tclargs adaptive` builds the 4-tracker version. The CSV vectors are for the
  1-tracker tile, so `replay.py` will report mismatches on that build. That's expected; it's for manual exploration only.
- Local proof before touching hardware: `sim/` replays the full `nominal` and `noisy_empty` scenarios through the bridge
  bit by bit (with a fast baud for speed), plus a short run at the real 115200 divisor. All pass.
