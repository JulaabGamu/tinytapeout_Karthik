/*
 * Basys 3 harness for tt_um_julaabgamu_rsa (test only; the tile sources in
 * ../../src are read, never modified).
 *
 * Clock: the 100 MHz board clock -> MMCM -> 10 MHz, the tile's target clock.
 *
 * sw[15] = 0  UART mode: the PC drives the tile through bridge.v (replay.py).
 * sw[15] = 1  Manual mode: sw[7:0] = data, sw[10:8] = address,
 *             btnU = one clean write strobe per press.
 * btnC        resets everything (hold it, release).
 *
 * led[7:0] = uo_out (register at the current address), led[8] = breath_tick,
 * led[9] = empty status, led[14] = UART activity, led[15] = manual mode.
 * 7-seg: [address] [blank] [uo_out hex]. Address 7 shows "7  A5".
 */
module basys3_top (
    input  wire        clk,       // 100 MHz
    input  wire        btnC,      // reset
    input  wire        btnU,      // manual write strobe
    input  wire [15:0] sw,
    input  wire        RsRx,      // from PC
    output wire        RsTx,      // to PC
    output wire [15:0] led,
    output wire [6:0]  seg,
    output wire        dp,
    output wire [3:0]  an
);

  // ---------------- 100 MHz -> 10 MHz ----------------
  wire clk_fb, clk10_unbuf, clk10, locked;
  MMCME2_BASE #(
      .CLKIN1_PERIOD   (10.0),
      .CLKFBOUT_MULT_F (10.0),   // VCO = 1000 MHz
      .DIVCLK_DIVIDE   (1),
      .CLKOUT0_DIVIDE_F(100.0)   // 10 MHz
  ) u_mmcm (
      .CLKIN1(clk), .CLKFBIN(clk_fb), .CLKFBOUT(clk_fb),
      .CLKOUT0(clk10_unbuf), .LOCKED(locked), .RST(1'b0), .PWRDWN(1'b0),
      .CLKFBOUTB(), .CLKOUT0B(), .CLKOUT1(), .CLKOUT1B(), .CLKOUT2(), .CLKOUT2B(),
      .CLKOUT3(), .CLKOUT3B(), .CLKOUT4(), .CLKOUT5(), .CLKOUT6()
  );
  BUFG u_bufg (.I(clk10_unbuf), .O(clk10));

  // ---------------- reset ----------------
  reg [2:0] rst_sync;
  always @(posedge clk10 or negedge locked)
    if (!locked) rst_sync <= 3'b000;
    else         rst_sync <= {rst_sync[1:0], ~btnC};
  wire rst_n = rst_sync[2];

  // ---------------- mode select ----------------
  reg [1:0] manual_sync;
  always @(posedge clk10) manual_sync <= {manual_sync[0], sw[15]};
  wire manual = manual_sync[1];

  // ---------------- UART bridge ----------------
  wire [7:0] b_ui, uo_out, uio_out, uio_oe;
  wire [2:0] b_addr;
  wire       b_strobe, core_rst_n;
  bridge u_bridge (
      .clk(clk10), .rst_n(rst_n), .rx(RsRx), .tx(RsTx),
      .ui_in(b_ui), .addr(b_addr), .strobe(b_strobe), .core_rst_n(core_rst_n),
      .uo_out(uo_out), .tick(uio_out[5]), .status(uio_out[6])
  );

  // ---------------- manual strobe: debounced, one pulse per press ----------------
  wire m_strobe;
  debounce_pulse u_db (.clk(clk10), .rst_n(rst_n), .btn(btnU), .pulse(m_strobe));

  // ---------------- the tile ----------------
  wire [7:0] ui_in = manual ? sw[7:0] : b_ui;
  wire [2:0] addr  = manual ? sw[10:8] : b_addr;
  wire       wr    = manual ? m_strobe : b_strobe;
  wire [7:0] uio_in = {4'b0000, addr, wr};

  tt_um_julaabgamu_rsa u_tile (
      .ui_in(ui_in), .uo_out(uo_out),
      .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(1'b1), .clk(clk10), .rst_n(core_rst_n)
  );

  // ---------------- LEDs and display ----------------
  reg [21:0] act;   // stretch UART activity so it is visible
  always @(posedge clk10)
    if (!rst_n || !RsRx) act <= {22{1'b1}};
    else if (act != 0)   act <= act - 22'd1;

  assign led = {manual, (act != 0), 4'b0000, uio_out[6], uio_out[5], uo_out};

  sevenseg u_seg (
      .clk(clk10), .rst_n(rst_n),
      .d3({1'b0, addr}), .d2(4'h0), .d1(uo_out[7:4]), .d0(uo_out[3:0]),
      .blank_d2(1'b1), .seg(seg), .dp(dp), .an(an)
  );

  wire _unused = &{1'b0, uio_oe, uio_out[7], uio_out[4:0], sw[14:11]};

endmodule


// One strobe of 6 clocks per button press, after 10 ms of stable input.
module debounce_pulse (
    input  wire clk,
    input  wire rst_n,
    input  wire btn,
    output wire pulse
);
  reg [1:0]  sync;
  reg        stable;
  reg [16:0] cnt;     // 10 ms at 10 MHz = 100,000 clocks
  reg [2:0]  width;

  always @(posedge clk) begin
    if (!rst_n) begin
      sync <= 2'b00; stable <= 1'b0; cnt <= 17'd0; width <= 3'd0;
    end else begin
      sync <= {sync[0], btn};
      if (sync[1] == stable) cnt <= 17'd0;
      else if (cnt == 17'd99_999) begin
        cnt <= 17'd0;
        stable <= sync[1];
        if (sync[1]) width <= 3'd6;   // press -> pulse
      end else cnt <= cnt + 17'd1;
      if (width != 0) width <= width - 3'd1;
    end
  end
  assign pulse = (width != 0);
endmodule


// 4-digit multiplexed hex display (Basys 3: segments and anodes active low).
module sevenseg (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [3:0] d3, d2, d1, d0,
    input  wire       blank_d2,
    output reg  [6:0] seg,
    output wire       dp,
    output reg  [3:0] an
);
  reg [15:0] refresh;   // digit changes every 2^14 clocks = 1.6 ms
  always @(posedge clk)
    if (!rst_n) refresh <= 16'd0;
    else        refresh <= refresh + 16'd1;

  wire [1:0] sel = refresh[15:14];
  reg  [3:0] nib;
  always @(*) begin
    case (sel)
      2'd0: begin nib = d0; an = 4'b1110; end
      2'd1: begin nib = d1; an = 4'b1101; end
      2'd2: begin nib = d2; an = blank_d2 ? 4'b1111 : 4'b1011; end
      default: begin nib = d3; an = 4'b0111; end
    endcase
    case (nib)        // gfedcba, active low
      4'h0: seg = 7'b1000000; 4'h1: seg = 7'b1111001; 4'h2: seg = 7'b0100100;
      4'h3: seg = 7'b0110000; 4'h4: seg = 7'b0011001; 4'h5: seg = 7'b0010010;
      4'h6: seg = 7'b0000010; 4'h7: seg = 7'b1111000; 4'h8: seg = 7'b0000000;
      4'h9: seg = 7'b0010000; 4'hA: seg = 7'b0001000; 4'hB: seg = 7'b0000011;
      4'hC: seg = 7'b1000110; 4'hD: seg = 7'b0100001; 4'hE: seg = 7'b0000110;
      default: seg = 7'b0001110;
    endcase
  end
  assign dp = 1'b1;
endmodule
