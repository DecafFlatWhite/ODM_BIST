# ODM-BIST | ModelSim / Questa | Python 3.10+ on PATH
# Extract the ZIP and cd to this folder in the ModelSim Transcript.
# The macro compiles everything. No ModelSim project or manual vlog is needed.
#   do run_demo.do 50 auto adder       run the supplied adder immediately
#   do run_demo.do 50 auto             use config.json and benchmarks/c1908.v
#   do run_demo.do 50 auto other.json  use a different CUT
#   do run_demo.do 50 auto adder clean stop after clean verification
#   do run_demo.do fault               retest the last verified design
#
# The supplied adder with 50 auto gives clean MISR 0x17 and count 1431.
# For a different combinational CUT, copy config.json to other.json and edit
# the benchmark, masks, seed and test length. Put the standalone file in
# benchmarks/<benchmark>.v. The module name defaults to the benchmark name.
# Optional JSON keys "top" and "source" override the module name and file path.
# Rerun the full command after a design or settings change.
#
# Edit ODM_FAULT_NET at the top of tb/tb_demo.v and use the last command
# to test another net without regenerating the clean references. It tests
# stuck-at-0 and stuck-at-1 independently. A 0 pass flag means detection.
# generated/faults.csv keeps one pair per design and site. Close it before reruns.
# both / misr_only / odm_only tell which signatures detected a response change.
# both_alias means the raw outputs changed but both signatures matched.
# unexposed means none of the sampled raw outputs changed.
# The final simulation shows the clean recovery. Inspect the CSV for fault trials.
#
# For Icarus Verilog, use the same sources and testbench from a terminal:
#   python3 -B tools/configure_bist.py run --config adder.json
#   python3 -B tools/configure_bist.py fault
# Omit --config adder.json for C1908. For synthesis use generated/configured.v
# alone, top bist_top. Do not compile the testbench or the RTL a second time.

onerror {abort}
if {![file isfile tools/configure_bist.py] || ![file isfile tb/tb_demo.v]} {
    error "Change to the extracted project folder first. Current folder is [pwd]."
}
set odm_python {}
foreach candidate {{py -3} python3 python} {
    if {![catch {exec {*}$candidate -B -c {import sys; sys.exit(sys.version_info < (3, 10))}}]} {
        set odm_python [list {*}$candidate -B tools/configure_bist.py]
        break
    }
}
if {![llength $odm_python]} {error "Install Python 3.10+ on PATH and restart ModelSim."}

set odm_opts {}
set odm_mode full
if {[info exists 1] && [set 1] eq "fault"} {
    if {[info exists 2]} {error "Use do run_demo.do fault alone to keep the last verified settings."}
    set odm_mode fault
} else {
    if {[info exists 1]} {lappend odm_opts --budget [set 1]}
    if {[info exists 2]} {lappend odm_opts --method [set 2]}
    if {[info exists 3]} {
        set odm_config [set 3]
        if {$odm_config eq "adder"} {set odm_config adder.json}
        if {$odm_config eq "c1908"} {set odm_config config.json}
        lappend odm_opts --config $odm_config
    }
    if {[info exists 4]} {
        if {[set 4] ne "clean" || [info exists 5]} {
            error "Use do run_demo.do <budget> <method> <config.json> with optional clean."
        }
        set odm_mode clean
    }
}

# The macro closes the previous simulation and reuses the local work library.
puts "ODM project  [pwd]"
catch {quit -sim}
if {![file isdirectory work]} {vlib work}

if {$odm_mode ne "fault"} {
    puts "1. Calibrating the fault-free CUT with the modifier disabled"
    puts [exec {*}$odm_python prepare {*}$odm_opts 2>@1]
    vlog +incdir+generated +define+ODM_CALIBRATE generated/calibration.v tb/tb_demo.v
    vsim -onfinish stop -voptargs=+acc work.tb_demo +ODM_AUTO
    run -all
    if {![file isfile generated/raw.ok]} {error "Calibration failed. Check the first FAIL message."}
    quit -sim

    puts "2. Selecting cubes and checking the configured clean design"
    puts [exec {*}$odm_python select 2>@1]
    vlog +incdir+generated generated/configured.v tb/tb_demo.v
    vsim -onfinish stop -voptargs=+acc work.tb_demo +ODM_AUTO
    run -all
    if {![file isfile generated/verified.ok]} {error "Configured clean test failed. No faults injected."}
    puts [exec {*}$odm_python export 2>@1]
    if {$odm_mode eq "full"} {quit -sim}
}

if {$odm_mode ne "clean"} {
    puts "3. Testing one net with frozen settings"
    puts [exec {*}$odm_python begin-fault 2>@1]
    vlog +incdir+generated +define+ODM_FAULT generated/configured.v tb/tb_demo.v
    vsim -onfinish stop -voptargs=+acc work.tb_demo +ODM_AUTO
    run -all
    puts [exec {*}$odm_python end-fault 2>@1]
}
