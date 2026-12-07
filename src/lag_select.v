/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * lag_select: knee of the 4 adaptive trackers' running averages.
 *
 *   top       = max(avg0..avg3)
 *   threshold = top - top/8
 *   best      = lowest index i with avg_i >= threshold
 *
 * Why not argmax: peak-valley RSA rises with lag and then plateaus at ~2A once
 * the delayed windows capture the RR extremes. Argmax lands anywhere on the
 * plateau; the knee (first tap on it) is what tracks the physiological lag.
 * Purely combinational; project.v registers the result after each RESP.
 */

`default_nettype none

module lag_select (
    input  wire [14:0] avg0,
    input  wire [14:0] avg1,
    input  wire [14:0] avg2,
    input  wire [14:0] avg3,
    output wire [1:0]  best
);

  wire [14:0] m01  = (avg1 > avg0) ? avg1 : avg0;
  wire [14:0] m23  = (avg3 > avg2) ? avg3 : avg2;
  wire [14:0] top  = (m23 > m01) ? m23 : m01;
  wire [14:0] thr  = top - {3'b000, top[14:3]};   // never underflows

  assign best = (avg0 >= thr) ? 2'd0 :
                (avg1 >= thr) ? 2'd1 :
                (avg2 >= thr) ? 2'd2 : 2'd3;

endmodule
