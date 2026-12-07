/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * lag_select: argmax over the 4 adaptive trackers' running averages.
 * Strict '>' comparisons mean the lowest index wins a tie, matching the model.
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

  wire        b01   = avg1 > avg0;
  wire [14:0] m01   = b01 ? avg1 : avg0;
  wire [1:0]  i01   = b01 ? 2'd1 : 2'd0;

  wire        b012  = avg2 > m01;
  wire [14:0] m012  = b012 ? avg2 : m01;
  wire [1:0]  i012  = b012 ? 2'd2 : i01;

  wire        b0123 = avg3 > m012;
  assign best = b0123 ? 2'd3 : i012;

endmodule
