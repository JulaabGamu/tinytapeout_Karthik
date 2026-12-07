/*
 * Copyright (c) 2026 Karthik
 * SPDX-License-Identifier: Apache-2.0
 *
 * StreamCore - a tiny event-driven programmable core running the RSA workload.
 * Spec: docs/streamcore_spec.md. Cycle-accurate reference: tools/emu.py.
 *
 * One instruction per clock, no pipeline. A bus write to RR_HI, RESP or CTRL
 * starts the program at that event's entry point; the core runs until HALT.
 * uio_out[7] (busy) is high for exactly the cycles an event takes.
 */

`default_nettype none

module tt_um_julaabgamu_streamcore (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,   // [0] wr_strobe, [3:1] addr
    output wire [7:0] uio_out,  // [5] tick, [6] status, [7] busy
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  localparam DEPTH = 104;   // programs/rsa.s is 98 words, rounded up to 8

  wire [2:0] addr = uio_in[3:1];
  wire [7:0] data = ui_in;

  // ---------------- bus: 2-flop sync + rising edge ----------------
  reg sync1, sync2, sync3;
  always @(posedge clk) begin
    if (!rst_n) begin
      sync1 <= 1'b0; sync2 <= 1'b0; sync3 <= 1'b0;
    end else begin
      sync1 <= uio_in[0]; sync2 <= sync1; sync3 <= sync2;
    end
  end
  wire wr = sync2 & ~sync3;

  reg  [7:0]  rr_lo, x_in, ctrl_in;
  reg  [11:0] rr_in;
  reg  [3:0]  lag, hyst;
  reg  [6:0]  ptr, rr_entry, ctrl_entry;
  reg         byte_hi;
  reg  [7:0]  lo_byte;
  // Program memory and register file are flat vectors on purpose: as arrays,
  // yosys infers memories and maps the register file to unreset flops.
  reg  [DEPTH*16-1:0] mem;

  // ---------------- core state ----------------
  reg         running;
  reg  [6:0]  pc;
  reg  [127:0] rf;   // r0..r7, r[k] = rf[16*k +: 16]
  reg         f_lt, f_eq;
  reg  [11:0] o_rsa;
  reg  [14:0] o_avg;
  reg  [7:0]  o_count;
  reg  [9:0]  o_s;
  reg  [1:0]  o_stat;   // {empty, tick}
  reg  [15:0] o_hist;

  // ---------------- decode ----------------
  wire [15:0] ins  = (pc < DEPTH) ? mem[16*pc +: 16] : 16'd0;
  wire [3:0]  op   = ins[15:12];
  wire [2:0]  rd   = ins[11:9];
  wire [2:0]  rs   = ins[8:6];
  wire        imm  = ins[5];
  wire [15:0] a    = rf[16*rs +: 16];
  wire [15:0] b    = imm ? {{11{ins[4]}}, ins[4:0]} : rf[16*ins[2:0] +: 16];
  wire [6:0]  pc1  = pc + 7'd1;

  wire signed [15:0] as = a;
  wire signed [15:0] bs = b;
  wire lt = as < bs;
  wire eq = a == b;

  reg [15:0] alu;
  always @(*) begin
    case (op)
      4'd2:    alu = a + b;
      4'd3:    alu = a - b;
      4'd4:    alu = a & b;
      4'd5:    alu = a | b;
      4'd6:    alu = a ^ b;
      4'd7:    alu = lt ? a : b;               // MIN (signed)
      4'd8:    alu = lt ? b : a;               // MAX (signed)
      4'd9:    alu = a << b[3:0];
      default: alu = $unsigned(as >>> b[3:0]); // SHR arithmetic
    endcase
  end

  reg [15:0] in_val;
  always @(*) begin
    case (ins[4:0])
      5'd0:    in_val = {{8{x_in[7]}}, x_in};
      5'd1:    in_val = {4'd0, rr_in};
      5'd2:    in_val = {12'd0, lag};
      5'd3:    in_val = {12'd0, hyst};
      5'd4:    in_val = {8'd0, ctrl_in};
      5'd16:   in_val = {4'd0, o_rsa};
      5'd17:   in_val = {1'b0, o_avg};
      5'd18:   in_val = {8'd0, o_count};
      5'd19:   in_val = {6'd0, o_s};
      5'd20:   in_val = {14'd0, o_stat};
      5'd21:   in_val = o_hist;
      default: in_val = 16'd0;
    endcase
  end

  reg skip_take;
  always @(*) begin
    case (ins[2:0])
      3'd0:    skip_take = f_lt;
      3'd1:    skip_take = ~f_lt;
      3'd2:    skip_take = f_eq;
      3'd3:    skip_take = ~f_eq;
      3'd4:    skip_take = ~f_lt & ~f_eq;
      3'd5:    skip_take = f_lt | f_eq;
      default: skip_take = 1'b0;
    endcase
  end

  // ---------------- sequential ----------------
  always @(posedge clk) begin
    if (!rst_n) begin
      rr_lo <= 8'd0; x_in <= 8'd0; ctrl_in <= 8'd0; rr_in <= 12'd0;
      lag <= 4'd0; hyst <= 4'd0;
      ptr <= 7'd0; rr_entry <= 7'd0; ctrl_entry <= 7'd0;
      byte_hi <= 1'b0; lo_byte <= 8'd0;
      running <= 1'b0; pc <= 7'd0;
      f_lt <= 1'b0; f_eq <= 1'b0;
      o_rsa <= 12'd0; o_avg <= 15'd0; o_count <= 8'd0; o_s <= 10'd0;
      o_stat <= 2'd0; o_hist <= 16'd0;
    end else begin
      // ---- bus writes (host waits for busy low before the next event) ----
      if (wr) begin
        case (addr)
          3'd0: rr_lo <= data;
          3'd1: begin rr_in <= {data[3:0], rr_lo}; pc <= rr_entry;   running <= 1'b1; end
          3'd2: begin x_in  <= data;               pc <= 7'd0;       running <= 1'b1; end
          3'd3: lag <= data[3:0];
          3'd4: hyst <= data[3:0];
          3'd5: begin ctrl_in <= data;             pc <= ctrl_entry; running <= 1'b1; end
          3'd6: begin
            if (!byte_hi) lo_byte <= data;
            else          ptr <= ptr + 7'd1;   // word written by the mem generate block
            byte_hi <= ~byte_hi;
          end
          default: begin  // 7: PROG_CTRL
            if (data[7]) begin
              if (data[0]) ctrl_entry <= ptr;
              else         rr_entry   <= ptr;
            end else begin
              ptr <= data[6:0];
              byte_hi <= 1'b0;
            end
          end
        endcase
      end else if (running) begin
        // ---- execute one instruction ----
        pc <= pc1;
        case (op)
          4'd0:  running <= 1'b0;                                   // HALT
          4'd11: begin f_lt <= lt; f_eq <= eq; end                  // CMP
          4'd12: if (skip_take) pc <= pc + 7'd2;                    // SKIP
          4'd13: pc <= ins[6:0];                                    // JMP
          4'd15: case (ins[4:0])                                    // OUT
                   5'd0: o_rsa   <= a[11:0];
                   5'd1: o_avg   <= a[14:0];
                   5'd2: o_count <= a[7:0];
                   5'd3: o_s     <= a[9:0];
                   5'd4: o_stat  <= a[1:0];
                   5'd5: o_hist  <= a;
                   default: ;
                 endcase
          default: ;                                                // LDI/IN/ALU write rf below
        endcase
      end
    end
  end

  // ---------------- program memory and register file writes ----------------
  // One write enable per word with a constant index, so synthesis builds a
  // decoder instead of a shifter across the whole vector.
  wire prog_we = wr && addr == 3'd6 && byte_hi;

  wire rf_we = !wr && running && (op == 4'd1 || op == 4'd14 || (op >= 4'd2 && op <= 4'd10));
  wire [15:0] rf_wdata = (op == 4'd1)  ? {{7{ins[8]}}, ins[8:0]} :
                         (op == 4'd14) ? in_val : alu;

  genvar k;
  generate
    for (k = 0; k < DEPTH; k = k + 1) begin : g_mem
      always @(posedge clk) begin
        if (!rst_n)
          mem[16*k +: 16] <= 16'd0;
        else if (prog_we && ptr == k)
          mem[16*k +: 16] <= {data, lo_byte};
      end
    end
    for (k = 0; k < 8; k = k + 1) begin : g_rf
      // reset values: r3 = 0x1000 (min_insp empty), r4 = 0xFFFF (max_exp empty = -1)
      localparam [15:0] INIT = (k == 3) ? 16'h1000 : (k == 4) ? 16'hFFFF : 16'h0000;
      always @(posedge clk) begin
        if (!rst_n)
          rf[16*k +: 16] <= INIT;
        else if (rf_we && rd == k)
          rf[16*k +: 16] <= rf_wdata;
      end
    end
  endgenerate

  // ---------------- read mux (identical map to the dedicated engine) ----------------
  wire delayed = o_hist[lag];
  reg [7:0] rdata;
  always @(*) begin
    case (addr)
      3'd0:    rdata = o_rsa[7:0];
      3'd1:    rdata = {2'b00, o_stat[1], o_stat[0], o_rsa[11:8]};
      3'd2:    rdata = o_avg[7:0];
      3'd3:    rdata = {1'b0, o_avg[14:8]};
      3'd4:    rdata = o_count;
      3'd5:    rdata = o_s[9:2];
      3'd6:    rdata = {o_hist[0], delayed, 2'b00, lag};
      default: rdata = 8'hA5;
    endcase
  end

  assign uo_out  = rdata;
  assign uio_out = {running, o_stat[1], o_stat[0], 5'b0};
  assign uio_oe  = 8'b1110_0000;

  wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule
