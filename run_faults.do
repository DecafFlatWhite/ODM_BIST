# Multi-fault Verilog-2005 testbench. Run in the ODM_BIST project root.
# Install Python 3.10+ on PATH. No edits to tb_demo.v or the RTL are needed.
#
# Already verified this design with run_demo.do? Start here:
#   do run_faults.do                       use fault_plan.csv
#   do run_faults.do list                  write generated/fault_sites.csv only
#   do run_faults.do my_trials.csv         use a custom list
#   do run_faults.do all                   single SA0/SA1 on each eligible net bit
#   do run_faults.do internal              same sweep for internal wires only
#   do run_faults.do outputs               same sweep for output net bits only
#
# Fresh copy or changed design? Build clean references first in the same command:
#   do run_faults.do 50 auto adder         included example
#   do run_faults.do 50 auto               config.json and benchmarks/c1908.v
#   do run_faults.do 50 auto other.json all
# Arguments are budget, method, optional JSON (or adder), optional plan.
#
# CSV header: trial,site,stuck_at
# A shared trial name applies all those rows SIMULTANEOUSLY. Different trial
# names run independently after reset. A single row means a single fault.
# Use a net name from generated/fault_sites.csv or its dut.cut_out[i] alias.
# Outputs are mapped to the corresponding CUT net. No HDL expressions.
# This covers declared top-level wires and output nets in a flat CUT.
# Inputs, registers, implicit nets, branch faults and child internals are excluded.
# "all" enumerates single faults only. Use the CSV for combinations.
#
# Each run writes plan.csv, results.csv and summary.json in a new directory
# under generated/fault_runs/. A pass flag of 0 indicates detection.
# changed_patterns counts differing raw output vectors. The first index is
# zero-based. both_alias means the raw output changed but neither path detected it.
# unexposed means these patterns produced no observable raw difference.
# A detected combination does not establish that every member was detected.
#
# Icarus equivalents from a terminal:
#   python3 -B tools/faults.py run --config adder.json
#   python3 -B tools/faults.py run
#   python3 -B tools/faults.py run all
# The original clean synthesis source remains generated/configured.v alone.

onerror {abort}
if {![file isfile tools/faults.py] || ![file isfile tb/tb_faults.v] ||
    ![file isfile tools/configure_bist.py] || ![file isfile run_demo.do]} {
    error "Change to the complete ODM_BIST project folder first. Current folder is [pwd]."
}
set mf_python {}
foreach mf_candidate {{py -3} python3 python} {
    if {![catch {exec {*}$mf_candidate -B -c {import sys; sys.exit(sys.version_info < (3, 10))}}]} {
        set mf_python [list {*}$mf_candidate -B tools/faults.py]
        break
    }
}
if {![llength $mf_python]} {error "Put Python 3.10+ on PATH and restart ModelSim."}

set mf_plan fault_plan.csv
if {[info exists 2]} {
    if {[info exists 5]} {error "Use do run_faults.do budget method config.json plan.csv"}
    set mf_config config.json
    if {[info exists 3]} {set mf_config [set 3]}
    if {[info exists 4]} {set mf_plan [set 4]}
    # Reuse the original two clean stages without the former one-site test.
    do run_demo.do [set 1] [set 2] $mf_config clean
} elseif {[info exists 1]} {
    set mf_plan [set 1]
}
puts [exec {*}$mf_python prepare $mf_plan 2>@1]
if {$mf_plan ne "list"} {
    catch {quit -sim}
    if {![file isdirectory work]} {vlib work}
    vlog +incdir+generated generated/configured.v tb/tb_faults.v
    vsim -onfinish stop -voptargs=+acc work.tb_faults
    run -all
    puts [exec {*}$mf_python finish 2>@1]
}
