/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * rsa_tracker: per-breath peak-valley RSA on one delayed-phase stream.
 *
 *   beat in delayed INSP -> min_insp = min(min_insp, RR)
 *   beat in delayed EXP  -> max_exp  = max(max_exp,  RR)
 *   delayed EXP -> INSP (end of breath):
 *       both windows saw a beat: RSA = max(0, max_exp - min_insp)
 *                                AVG += ((RSA<<3) - AVG) >>> 3   (Q12.3)
 *                                tick ^= 1, count++
 *       otherwise:               empty = 1 (sticky)
 *       then reset the windows.
 *
 * `delayed` is the live tap value. ev_resp must arrive one clock AFTER the lag
 * line shifted, so `delayed` already reflects the new sample.
 */

`default_nettype none

module rsa_tracker (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        ev_rr,
    input  wire [11:0] rr,
    input  wire        ev_resp,
    input  wire        delayed,       // 0 = INSP, 1 = EXP
    input  wire        clear_stats,
    input  wire        clear_status,
    output reg  [11:0] rsa,
    output reg  [14:0] avg,
    output reg  [7:0]  count,
    output reg         tick,
    output reg         empty,
    // exposed for unit tests
    output reg  [11:0] min_insp,
    output reg  [11:0] max_exp,
    output reg         seen_insp,
    output reg         seen_exp
);

  reg prev_delayed;

  wire breath_end = ev_resp && prev_delayed && !delayed;
  wire have_both  = seen_insp && seen_exp;

  wire [11:0] rsa_new = (max_exp > min_insp) ? (max_exp - min_insp) : 12'd0;

  // 16-bit signed difference: (RSA<<3) and AVG are both Q12.3, up to 32760.
  wire signed [15:0] avg_diff = $signed({1'b0, rsa_new, 3'b000}) - $signed({1'b0, avg});
  wire signed [15:0] avg_step = avg_diff >>> 3;
  wire        [15:0] avg_sum  = {1'b0, avg} + avg_step;
  wire        [14:0] avg_new  = avg_sum[14:0];
  wire _unused_carry = avg_sum[15];  // never set: AVG stays in 0..32760

  always @(posedge clk) begin
    if (!rst_n) begin
      rsa          <= 12'd0;
      avg          <= 15'd0;
      count        <= 8'd0;
      tick         <= 1'b0;
      empty        <= 1'b0;
      min_insp     <= 12'd4095;
      max_exp      <= 12'd0;
      seen_insp    <= 1'b0;
      seen_exp     <= 1'b0;
      prev_delayed <= 1'b0;
    end else begin
      if (clear_status)
        empty <= 1'b0;

      if (clear_stats) begin
        rsa       <= 12'd0;
        avg       <= 15'd0;
        count     <= 8'd0;
        min_insp  <= 12'd4095;
        max_exp   <= 12'd0;
        seen_insp <= 1'b0;
        seen_exp  <= 1'b0;
      end else if (ev_rr) begin
        if (!delayed) begin
          if (rr < min_insp) min_insp <= rr;
          seen_insp <= 1'b1;
        end else begin
          if (rr > max_exp) max_exp <= rr;
          seen_exp <= 1'b1;
        end
      end else if (ev_resp) begin
        prev_delayed <= delayed;
        if (breath_end) begin
          if (have_both) begin
            rsa   <= rsa_new;
            avg   <= avg_new;
            tick  <= ~tick;
            count <= count + 8'd1;
          end else begin
            empty <= 1'b1;
          end
          min_insp  <= 12'd4095;
          max_exp   <= 12'd0;
          seen_insp <= 1'b0;
          seen_exp  <= 1'b0;
        end
      end
    end
  end

endmodule
