/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * resp_phase: one-pole IIR smoothing + hysteresis breathing-phase detector.
 *
 *   s += ((x << 2) - s) >>> 2        s is 10-bit signed, Q8.2
 *   INSP: s < peak - (H<<2)   -> EXP, trough = s   else peak   = max(peak, s)
 *   EXP:  s > trough + (H<<2) -> INSP, peak = s    else trough = min(trough, s)
 *
 * Area trick: peak is only meaningful in INSP and trough only in EXP, so one
 * register `ext` (the current extreme) holds whichever is live. The outputs are
 * identical to the model, which keeps both.
 *
 * phase_next is combinational so lag_line can shift in the new phase on the
 * same clock edge that s and phase update.
 */

`default_nettype none

module resp_phase (
    input  wire              clk,
    input  wire              rst_n,
    input  wire              en,         // one pulse per respiration sample
    input  wire signed [7:0] x,
    input  wire        [3:0] hyst,
    output reg  signed [9:0] s,
    output reg               phase,      // 0 = INSP, 1 = EXP
    output wire              phase_next,
    output wire signed [9:0] ext         // peak in INSP, trough in EXP (for unit tests)
);

  reg signed [9:0] ext_r;
  assign ext = ext_r;

  // 11-bit signed arithmetic everywhere so nothing can wrap.
  // x << 2, sign-extended to 11 bits BY HAND. A concatenation is always unsigned
  // in Verilog, so `{x, 2'b00}` alone would be zero-extended and every negative
  // sample would become a large positive one.
  wire signed [10:0] x4     = {x[7], x, 2'b00};
  wire signed [10:0] s_ext  = {s[9], s};
  wire signed [10:0] delta  = x4 - s_ext;                     // range -1020..1020
  wire signed [10:0] step   = delta >>> 2;                    // arithmetic shift = floor, like Python >>
  wire signed [10:0] s_sum  = s_ext + step;                   // always lands in -512..511
  wire signed [9:0]  s_new  = s_sum[9:0];
  wire _unused_carry = s_sum[10];  // never set: s_new is provably in -512..511

  wire signed [10:0] s_new_ext = {s_new[9], s_new};
  wire signed [10:0] ext_ext   = {ext_r[9], ext_r};
  wire signed [10:0] hq        = {5'd0, hyst, 2'b00};          // H << 2, positive

  wire to_exp  = (phase == 1'b0) && (s_new_ext < ext_ext - hq);
  wire to_insp = (phase == 1'b1) && (s_new_ext > ext_ext + hq);
  wire flip    = to_exp | to_insp;

  // Keep tracking the extreme when not flipping.
  wire new_peak   = (phase == 1'b0) && (s_new_ext > ext_ext);
  wire new_trough = (phase == 1'b1) && (s_new_ext < ext_ext);

  assign phase_next = phase ^ flip;

  always @(posedge clk) begin
    if (!rst_n) begin
      s     <= 10'sd0;
      phase <= 1'b0;
      ext_r <= 10'sd0;
    end else if (en) begin
      s     <= s_new;
      phase <= phase_next;
      if (flip || new_peak || new_trough)
        ext_r <= s_new;
    end
  end

endmodule
