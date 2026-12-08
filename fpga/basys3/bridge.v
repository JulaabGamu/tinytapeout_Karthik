/*
 * UART -> Tiny Tapeout pin bridge (Basys 3 test harness, not part of the tile).
 *
 * Drives the tile's pins exactly like an external host would, so the board
 * test exercises the same write/read protocol as test/test.py.
 *
 * Commands from the PC (115200 8N1), each answered with a 9-byte dump:
 *   'W' addr data   write `data` to `addr` (pin protocol), then dump
 *   'R'             dump only
 *   'Z'             hold the tile in reset for 16 clocks, then dump
 * Dump = reg0..reg7 (uo_out with uio[3:1] = 0..7), then {6'b0, status, tick}.
 * Any other byte is ignored, so a desynchronised PC can resync by sending 'R'.
 */
module bridge #(
    parameter CLKS_PER_BIT = 87  // 10 MHz / 115200
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       rx,
    output wire       tx,
    // to/from the tile
    output reg  [7:0] ui_in,
    output reg  [2:0] addr,
    output reg        strobe,
    output wire       core_rst_n,
    input  wire [7:0] uo_out,
    input  wire       tick,
    input  wire       status
);

  // ---------------- UART receive ----------------
  reg [1:0]  rx_sync;
  reg [7:0]  rx_cnt;
  reg [3:0]  rx_bit;
  reg [7:0]  rx_shift;
  reg        rx_busy;
  reg        rx_valid;
  reg [7:0]  rx_data;

  always @(posedge clk) begin
    if (!rst_n) begin
      rx_sync  <= 2'b11;
      rx_cnt   <= 8'd0;
      rx_bit   <= 4'd0;
      rx_shift <= 8'd0;
      rx_busy  <= 1'b0;
      rx_valid <= 1'b0;
      rx_data  <= 8'd0;
    end else begin
      rx_sync  <= {rx_sync[0], rx};
      rx_valid <= 1'b0;
      if (!rx_busy) begin
        if (!rx_sync[1]) begin            // start bit edge
          rx_busy <= 1'b1;
          rx_cnt  <= CLKS_PER_BIT / 2;    // sample mid-bit
          rx_bit  <= 4'd0;
        end
      end else if (rx_cnt != 0) begin
        rx_cnt <= rx_cnt - 8'd1;
      end else begin
        rx_cnt <= CLKS_PER_BIT - 1;
        rx_bit <= rx_bit + 4'd1;
        if (rx_bit == 4'd0) begin
          if (rx_sync[1]) rx_busy <= 1'b0;  // false start
        end else if (rx_bit <= 4'd8) begin
          rx_shift <= {rx_sync[1], rx_shift[7:1]};
        end else begin                      // stop bit
          rx_busy  <= 1'b0;
          rx_valid <= rx_sync[1];
          rx_data  <= rx_shift;
        end
      end
    end
  end

  // ---------------- UART transmit ----------------
  reg [9:0] tx_shift;
  reg [7:0] tx_cnt;
  reg [3:0] tx_left;
  reg       tx_start;
  reg [7:0] tx_byte;
  wire      tx_busy = (tx_left != 0);
  assign tx = tx_shift[0];

  always @(posedge clk) begin
    if (!rst_n) begin
      tx_shift <= 10'h3FF;
      tx_cnt   <= 8'd0;
      tx_left  <= 4'd0;
    end else if (tx_start && !tx_busy) begin
      tx_shift <= {1'b1, tx_byte, 1'b0};
      tx_cnt   <= CLKS_PER_BIT - 1;
      tx_left  <= 4'd10;
    end else if (tx_busy) begin
      if (tx_cnt != 0) begin
        tx_cnt <= tx_cnt - 8'd1;
      end else begin
        tx_cnt   <= CLKS_PER_BIT - 1;
        tx_shift <= {1'b1, tx_shift[9:1]};
        tx_left  <= tx_left - 4'd1;
      end
    end
  end

  // ---------------- command FSM ----------------
  localparam S_IDLE   = 4'd0,
             S_ADDR   = 4'd1,   // 'W': wait for addr byte
             S_DATA   = 4'd2,   // 'W': wait for data byte
             S_SETUP  = 4'd3,   // data/addr stable, strobe low
             S_HIGH   = 4'd4,   // strobe high
             S_LOW    = 4'd5,   // strobe low, let the result settle
             S_RESET  = 4'd6,   // tile held in reset
             S_RADDR  = 4'd7,   // set read address
             S_RWAIT  = 4'd8,   // let uo_out settle
             S_RSEND  = 4'd9,   // start sending the byte
             S_RDONE  = 4'd10;  // wait for the byte to go out

  reg [3:0] state;
  reg [4:0] wait_cnt;
  reg [3:0] ridx;           // 0..7 registers, 8 = status byte
  reg       hold_rst;
  assign core_rst_n = rst_n & ~hold_rst;

  always @(posedge clk) begin
    if (!rst_n) begin
      state    <= S_IDLE;
      wait_cnt <= 5'd0;
      ridx     <= 4'd0;
      hold_rst <= 1'b0;
      ui_in    <= 8'd0;
      addr     <= 3'd0;
      strobe   <= 1'b0;
      tx_start <= 1'b0;
      tx_byte  <= 8'd0;
    end else begin
      tx_start <= 1'b0;
      case (state)
        S_IDLE: if (rx_valid) begin
          if (rx_data == "W") state <= S_ADDR;
          else if (rx_data == "R") begin ridx <= 4'd0; state <= S_RADDR; end
          else if (rx_data == "Z") begin hold_rst <= 1'b1; wait_cnt <= 5'd16; state <= S_RESET; end
        end
        S_ADDR: if (rx_valid) begin addr <= rx_data[2:0]; state <= S_DATA; end
        S_DATA: if (rx_valid) begin ui_in <= rx_data; wait_cnt <= 5'd2; state <= S_SETUP; end
        S_SETUP: if (wait_cnt != 0) wait_cnt <= wait_cnt - 5'd1;
                 else begin strobe <= 1'b1; wait_cnt <= 5'd4; state <= S_HIGH; end
        S_HIGH:  if (wait_cnt != 0) wait_cnt <= wait_cnt - 5'd1;
                 else begin strobe <= 1'b0; wait_cnt <= 5'd8; state <= S_LOW; end
        S_LOW:   if (wait_cnt != 0) wait_cnt <= wait_cnt - 5'd1;
                 else begin ridx <= 4'd0; state <= S_RADDR; end
        S_RESET: if (wait_cnt != 0) wait_cnt <= wait_cnt - 5'd1;
                 else begin hold_rst <= 1'b0; ridx <= 4'd0; state <= S_RADDR; end
        S_RADDR: begin
          if (ridx < 4'd8) addr <= ridx[2:0];
          wait_cnt <= 5'd2;
          state <= S_RWAIT;
        end
        S_RWAIT: if (wait_cnt != 0) wait_cnt <= wait_cnt - 5'd1;
                 else begin
                   tx_byte <= (ridx < 4'd8) ? uo_out : {6'b0, status, tick};
                   state   <= S_RSEND;
                 end
        S_RSEND: if (!tx_busy) begin tx_start <= 1'b1; state <= S_RDONE; end
        S_RDONE: if (!tx_start && !tx_busy) begin
          if (ridx == 4'd8) state <= S_IDLE;
          else begin ridx <= ridx + 4'd1; state <= S_RADDR; end
        end
        default: state <= S_IDLE;
      endcase
    end
  end

endmodule
