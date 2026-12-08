# Local check of the UART bridge + tile (no Vivado needed): make -B
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
CPB ?= 4
VERILOG_SOURCES = $(wildcard $(PWD)/../../../src/*.v) $(PWD)/../bridge.v $(PWD)/tb_bridge.v
COMPILE_ARGS += -DCPB=$(CPB) -DRSA_ADAPTIVE=0
export CPB
COCOTB_TOPLEVEL = tb_bridge
COCOTB_TEST_MODULES = test_bridge
include $(shell cocotb-config --makefiles)/Makefile.sim
