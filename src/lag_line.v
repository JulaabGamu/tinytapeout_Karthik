/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * lag_line: 32-deep shift register of phase bits, one shift per respiration
 * sample. line[0] is the phase just computed; line[k] is the phase k samples
 * ago. tap_out = line[tap] (a 32:1 mux) is the lag-compensated phase.
 * The whole line is exported so the adaptive build can take fixed taps
 * 0/8/16/24 without extra muxes.
 */

`default_nettype none

module lag_line (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        phase_in,
    input  wire [4:0]  tap,
    output reg  [31:0] line,
    output wire        tap_out
);

  always @(posedge clk) begin
    if (!rst_n)
      line <= 32'd0;
    else if (en)
      line <= {line[30:0], phase_in};
  end

  assign tap_out = line[tap];

endmodule
