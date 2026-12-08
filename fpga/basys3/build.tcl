# Non-project Vivado build for the Basys 3 harness.
#   cd fpga/basys3
#   vivado -mode batch -source build.tcl                       (tile build, RSA_ADAPTIVE=0)
#   vivado -mode batch -source build.tcl -tclargs adaptive     (4-tracker build)
# Output: build/basys3_rsa.bit, plus timing/utilisation reports in build/.

set here  [file normalize [file dirname [info script]]]
set src   [file normalize [file join $here .. .. src]]
set out   [file join $here build]
file mkdir $out

set adaptive 0
if {[llength $argv] > 0 && [lindex $argv 0] eq "adaptive"} { set adaptive 1 }

# The tile RTL is read straight from ../../src (never copied or edited).
read_verilog [glob [file join $src *.v]]
read_verilog [file join $here bridge.v] [file join $here basys3_top.v]
read_xdc     [file join $here basys3.xdc]

synth_design -top basys3_top -part xc7a35tcpg236-1 -verilog_define RSA_ADAPTIVE=$adaptive
opt_design
place_design
route_design

report_utilization    -file [file join $out utilization.rpt]
report_timing_summary -file [file join $out timing.rpt]
write_bitstream -force [file join $out basys3_rsa.bit]

set wns [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
puts "\n==== done: build/basys3_rsa.bit  (RSA_ADAPTIVE=$adaptive, worst setup slack $wns ns) ===="
if {$wns < 0} { puts "WARNING: timing not met, see build/timing.rpt" }
