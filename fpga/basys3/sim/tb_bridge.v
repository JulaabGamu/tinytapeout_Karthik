`default_nettype none
`timescale 1ns / 1ps
// Bridge + tile, as wired in basys3_top (minus MMCM, buttons and display).
module tb_bridge;
  reg  clk = 0, rst_n = 0, rx = 1;
  wire tx;
  wire [7:0] ui_in, uo_out, uio_out, uio_oe;
  wire [2:0] addr;
  wire strobe, core_rst_n;

  bridge #(.CLKS_PER_BIT(`CPB)) u_bridge (
      .clk(clk), .rst_n(rst_n), .rx(rx), .tx(tx),
      .ui_in(ui_in), .addr(addr), .strobe(strobe), .core_rst_n(core_rst_n),
      .uo_out(uo_out), .tick(uio_out[5]), .status(uio_out[6]));

  tt_um_julaabgamu_rsa u_tile (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in({4'b0, addr, strobe}),
      .uio_out(uio_out), .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(core_rst_n));
endmodule
