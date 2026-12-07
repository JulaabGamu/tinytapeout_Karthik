/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * RSA Vagal-Tone Engine - Tiny Tapeout top level.
 *
 * lag_div2 (CFG1[6]) makes the lag line shift on every 2nd sample, doubling
 * the lag range to 0..2.48 s at 25 Hz for one extra flop.
 *
 * Event timing for one RESP write (T = cycle of the bus_if pulse):
 *   T   : resp_phase updates s/phase, lag_line shifts in the new phase
 *   T+1 : trackers see the new delayed phase and may close a breath
 *   T+2 : (ADAPTIVE) best_lag re-registered from the updated averages
 * The host's minimum write spacing (3 clocks high + 3 low) is longer than this,
 * so events never overlap.
 */

`default_nettype none

module tt_um_julaabgamu_rsa (
    input  wire [7:0] ui_in,    // write data
    output wire [7:0] uo_out,   // read data for the selected address
    input  wire [7:0] uio_in,   // [0] wr_strobe, [3:1] addr
    output wire [7:0] uio_out,  // [5] breath_tick, [6] status
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  // 0 = one tracker at manual lag L (0..31). 1 = four trackers at taps 0/8/16/24.
  // Tests/lint pick a build with -DRSA_ADAPTIVE=1; hardening uses this default.
`ifndef RSA_ADAPTIVE
`define RSA_ADAPTIVE 1
`endif
  localparam ADAPTIVE = `RSA_ADAPTIVE;

  wire [2:0] addr = uio_in[3:1];

  // ---------------- bus interface ----------------
  wire [7:0]  rr_lo_unused;
  wire        ev_rr, ev_resp, clear_stats, clear_status;
  wire [11:0] rr;
  wire [7:0]  resp;
  wire [4:0]  lag;
  wire [3:0]  hyst;
  wire        adaptive_en, use_best_lag, lag_div2;

  bus_if u_bus (
      .clk(clk), .rst_n(rst_n),
      .wr_strobe(uio_in[0]), .addr(addr), .data(ui_in),
      .rr_lo(rr_lo_unused),
      .ev_rr(ev_rr), .rr(rr),
      .ev_resp(ev_resp), .resp(resp),
      .lag(lag), .hyst(hyst), .adaptive_en(adaptive_en), .use_best_lag(use_best_lag),
      .lag_div2(lag_div2),
      .clear_stats(clear_stats), .clear_status(clear_status)
  );

  // ---------------- respiration phase + lag line ----------------
  wire signed [9:0] s;
  wire signed [9:0] ext_unused;
  wire              phase, phase_next;

  resp_phase u_phase (
      .clk(clk), .rst_n(rst_n), .en(ev_resp),
      .x(resp), .hyst(hyst),
      .s(s), .phase(phase), .phase_next(phase_next), .ext(ext_unused)
  );

  wire [31:0] line;
  wire [4:0]  lag_used;
  wire        delayed_dbg;

  // 1-bit sample counter: with lag_div2 the line shifts on odd samples only.
  reg div_cnt;
  always @(posedge clk) begin
    if (!rst_n)       div_cnt <= 1'b0;
    else if (ev_resp) div_cnt <= ~div_cnt;
  end
  wire line_shift = ev_resp & (~lag_div2 | div_cnt);

  lag_line u_line (
      .clk(clk), .rst_n(rst_n), .en(line_shift),
      .phase_in(phase_next), .tap(lag_used),
      .line(line), .tap_out(delayed_dbg)
  );

  reg resp_done;  // ev_resp delayed by one clock, for the trackers
  always @(posedge clk) begin
    if (!rst_n) resp_done <= 1'b0;
    else        resp_done <= ev_resp;
  end

  // ---------------- trackers ----------------
  wire [11:0] rsa;
  wire [14:0] avg;
  wire [7:0]  count;
  wire        tick, empty;
  wire [1:0]  best_lag;

  generate
    if (ADAPTIVE) begin : g_adaptive
      wire [11:0] t_rsa   [0:3];
      wire [14:0] t_avg   [0:3];
      wire [7:0]  t_count [0:3];
      wire [3:0]  t_tick, t_empty;
      wire [11:0] t_min_unused [0:3];
      wire [11:0] t_max_unused [0:3];
      wire [3:0]  t_si_unused, t_se_unused;

      genvar i;
      for (i = 0; i < 4; i = i + 1) begin : g_trk
        rsa_tracker u_trk (
            .clk(clk), .rst_n(rst_n),
            .ev_rr(ev_rr), .rr(rr),
            .ev_resp(resp_done), .delayed(line[8*i]),
            .clear_stats(clear_stats), .clear_status(clear_status),
            .rsa(t_rsa[i]), .avg(t_avg[i]), .count(t_count[i]),
            .tick(t_tick[i]), .empty(t_empty[i]),
            .min_insp(t_min_unused[i]), .max_exp(t_max_unused[i]),
            .seen_insp(t_si_unused[i]), .seen_exp(t_se_unused[i])
        );
      end

      wire [1:0] best_now;
      lag_select u_sel (
          .avg0(t_avg[0]), .avg1(t_avg[1]), .avg2(t_avg[2]), .avg3(t_avg[3]),
          .best(best_now)
      );

      reg       best_upd;   // one clock after the trackers updated
      reg [1:0] best_r;
      always @(posedge clk) begin
        if (!rst_n) begin
          best_upd <= 1'b0;
          best_r   <= 2'd0;
        end else begin
          best_upd <= resp_done;
          if (clear_stats)
            best_r <= 2'd0;
          else if (best_upd && adaptive_en)
            best_r <= best_now;
        end
      end

      wire [1:0] sel = use_best_lag ? best_r : lag[4:3];

      assign best_lag = best_r;
      assign lag_used = {sel, 3'b000};
      assign rsa      = t_rsa[sel];
      assign avg      = t_avg[sel];
      assign count    = t_count[sel];
      assign tick     = t_tick[sel];
      assign empty    = t_empty[sel];

    end else begin : g_single
      wire [11:0] min_unused, max_unused;
      wire        si_unused, se_unused;

      rsa_tracker u_trk (
          .clk(clk), .rst_n(rst_n),
          .ev_rr(ev_rr), .rr(rr),
          .ev_resp(resp_done), .delayed(delayed_dbg),
          .clear_stats(clear_stats), .clear_status(clear_status),
          .rsa(rsa), .avg(avg), .count(count), .tick(tick), .empty(empty),
          .min_insp(min_unused), .max_exp(max_unused),
          .seen_insp(si_unused), .seen_exp(se_unused)
      );

      assign best_lag = 2'd0;
      assign lag_used = lag;
    end
  endgenerate

  // ---------------- read mux ----------------
  reg [7:0] rdata;
  always @(*) begin
    case (addr)
      3'd0:    rdata = rsa[7:0];
      3'd1:    rdata = {best_lag, empty, tick, rsa[11:8]};
      3'd2:    rdata = avg[7:0];
      3'd3:    rdata = {1'b0, avg[14:8]};
      3'd4:    rdata = count;
      3'd5:    rdata = s[9:2];
      3'd6:    rdata = {phase, delayed_dbg, 1'b0, lag_used};
      default: rdata = 8'hA5;
    endcase
  end

  assign uo_out  = rdata;
  assign uio_out = {1'b0, empty, tick, 5'b0};
  assign uio_oe  = 8'b0110_0000;

  // Unused inputs (uio[6:5] are outputs; uio[4], uio[7] reserved).
  wire _unused = &{ena, uio_in[7:4], rr_lo_unused, ext_unused, adaptive_en, use_best_lag,
                    lag, line, s[1:0], 1'b0};

endmodule
