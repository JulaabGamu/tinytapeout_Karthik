/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * bus_if: host write bus -> one-cycle event pulses and config registers.
 *
 * wr_strobe comes from outside the chip's clock domain, so it passes through
 * two flip-flops (a synchronizer) before anything looks at it. A third flop
 * remembers the previous synchronized value; "now high, before low" is the
 * rising edge, which lasts exactly one clock. That one-clock pulse is what
 * every write acts on, so a write is applied exactly once however long the
 * host holds the strobe.
 *
 * Data and address are read straight off the pins on the pulse cycle. That is
 * safe because the host keeps them stable while the strobe is high (>= 3 clocks)
 * and the pulse arrives 2 clocks after the rise.
 */

`default_nettype none

module bus_if (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_strobe,
    input  wire [2:0]  addr,
    input  wire [7:0]  data,

    output reg  [7:0]  rr_lo,
    output wire        ev_rr,        // pulse: beat committed, value on rr
    output wire [11:0] rr,
    output wire        ev_resp,      // pulse: respiration sample on resp
    output wire [7:0]  resp,
    output reg  [4:0]  lag,          // CFG0
    output reg  [3:0]  hyst,         // CFG1[3:0]
    output reg         adaptive_en,  // CFG1[4]
    output reg         use_best_lag, // CFG1[5]
    output reg         lag_div2,     // CFG1[6]
    output wire        clear_stats,  // pulse
    output wire        clear_status  // pulse
);

  reg sync1, sync2, sync3;

  always @(posedge clk) begin
    if (!rst_n) begin
      sync1 <= 1'b0;
      sync2 <= 1'b0;
      sync3 <= 1'b0;
    end else begin
      sync1 <= wr_strobe;
      sync2 <= sync1;
      sync3 <= sync2;
    end
  end

  wire wr = sync2 & ~sync3;  // rising edge of the synchronized strobe

  assign ev_rr        = wr && (addr == 3'd1);
  assign rr           = {data[3:0], rr_lo};
  assign ev_resp      = wr && (addr == 3'd2);
  assign resp         = data;
  assign clear_stats  = wr && (addr == 3'd5) && data[0];
  assign clear_status = wr && (addr == 3'd5) && data[1];

  always @(posedge clk) begin
    if (!rst_n) begin
      rr_lo        <= 8'd0;
      lag          <= 5'd0;
      hyst         <= 4'd0;
      adaptive_en  <= 1'b0;
      use_best_lag <= 1'b0;
      lag_div2     <= 1'b0;
    end else if (wr) begin
      case (addr)
        3'd0: rr_lo <= data;
        3'd3: lag <= data[4:0];
        3'd4: begin
          hyst         <= data[3:0];
          adaptive_en  <= data[4];
          use_best_lag <= data[5];
          lag_div2     <= data[6];
        end
        default: ;
      endcase
    end
  end

endmodule
