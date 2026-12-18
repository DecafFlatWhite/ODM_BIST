`timescale 1ns/1ps
// Verilog-2005 simulation only. Use run_faults.do with the verified bist_top.
// Each row of fault_plan.csv names one stuck signal. A shared trial name
// means all its signals are forced together before a single BIST start.
module tb_faults;
    `include "bist_config.vh"

    reg clk, rst, start, complete, failed;
    wire busy, done, misr_pass, odm_pass, valid, q, s, modified;
    wire [M-1:0] signature;
    wire [COUNT_W-1:0] count;
    wire [ADDR_W-1:0] addr;

    reg [N-1:0] clean_in [0:L-1];
    reg [M-1:0] clean_out [0:L-1];
    reg [M-1:0] first_xor;
    reg [COUNT_W-1:0] expected_count;
    integer trial, i, first_diff, changed, fd;

    bist_top dut (
        .clk(clk), .rst(rst), .start(start), .busy(busy), .done(done),
        .misr_signature(signature), .odm_signature(count),
        .misr_pass(misr_pass), .odm_pass(odm_pass),
        .trace_valid(valid), .trace_addr(addr),
        .trace_q(q), .trace_s(s), .trace_modified(modified)
    );

    // End run -all by stopping the clock. No ModelSim break at $finish.
    initial begin
        clk = 0;
        #5;
        while (!complete && !failed) begin
            clk = ~clk;
            #5;
        end
    end

    task fail;
        input [8*100-1:0] why;
        begin
            failed = 1;
            $display("FAIL trial=%0d pattern=%0d  %0s", trial, i, why);
            if (fd != 0) begin
                $fclose(fd);
                fd = 0;
            end
        end
    endtask

    // The generated case branches use literal net paths, never string lookups.
    // They define NUM_TRIALS, LOG_PATH, apply_faults, check_faults and release_faults.
    `include "multi_tasks.vh"

    // Trial 0 saves a clean response trace. Trials 1..NUM_TRIALS each
    // run one group. The final clean run checks that recovery succeeded.
    task run_bist;
        input inject;
        begin
            rst = 1;
            start = 0;
            i = 0;
            changed = 0;
            first_diff = -1;
            first_xor = 0;
            expected_count = 0;
            repeat (2) @(negedge clk);
            if ({busy,valid,done} !== 3'b000) begin
                fail("Reset did not return the BIST to idle");
                disable run_bist;
            end
            rst = 0;
            if (inject) apply_faults(trial);
            if (failed) disable run_bist;
            start = 1;
            @(negedge clk);
            start = 0;
            if (inject) check_faults(trial);
            if (failed) disable run_bist;

            // In this loop i counts patterns, regardless of the group size.
            for (i = 0; i < L; i = i + 1) begin
                @(posedge clk);
                if ({busy,valid,done} !== 3'b110 || addr !== i[ADDR_W-1:0]) begin
                    fail("Unexpected control or address");
                    disable run_bist;
                end
                if ((^{dut.cut_in,dut.cut_out,signature,count,q,s,modified}) === 1'bx ||
                    (i == 0 && dut.cut_in !== IPG_SEED)) begin
                    fail("X or Z in datapath, or unexpected seed");
                    disable run_bist;
                end
                if (count !== expected_count || q !== signature[M-1] || modified !== (q ^ s)) begin
                    fail("Inconsistent counter or pre-update quotient");
                    disable run_bist;
                end
                if (modified) expected_count = expected_count + 1'b1;
                if (trial == 0) begin
                    clean_in[i] = dut.cut_in;
                    clean_out[i] = dut.cut_out;
                end else begin
                    if (dut.cut_in !== clean_in[i]) begin
                        fail("Stimulus differs from the clean baseline");
                        disable run_bist;
                    end
                    if (dut.cut_out !== clean_out[i]) begin
                        if (changed == 0) begin
                            first_diff = i;
                            first_xor = clean_out[i] ^ dut.cut_out;
                        end
                        changed = changed + 1;
                    end
                end
            end

            @(negedge clk);
            if ({busy,valid,done} !== 3'b100) begin
                fail("Expected CHECK after final capture");
                disable run_bist;
            end
            @(negedge clk);
            if ({busy,valid,done} !== 3'b001 || count !== expected_count ||
                (^{count,signature,misr_pass,odm_pass}) === 1'bx) begin
                fail("Invalid completion, signatures or pass flags");
                disable run_bist;
            end
            if (misr_pass !== (signature == dut.REF_MISR) ||
                odm_pass !== (count == dut.REF_COUNT)) begin
                fail("Comparator disagrees with frozen references");
                disable run_bist;
            end
            if (changed == 0 && {misr_pass,odm_pass} !== 2'b11) begin
                fail("Signature changed without a raw response change");
                disable run_bist;
            end
            if (!inject && (changed != 0 || {misr_pass,odm_pass} !== 2'b11)) begin
                fail("Clean baseline or recovery failed");
                disable run_bist;
            end
            if (inject) check_faults(trial);
            if (failed) disable run_bist;
            $fdisplay(fd, "%0d,%0d,%0d,%h,%h,%0d,%b,%b", trial, first_diff,
                      changed, first_xor, signature, count, misr_pass, odm_pass);
            if (inject) begin
                if (NUM_TRIALS <= 20 || trial % 50 == 0 || trial == NUM_TRIALS)
                    $display("Trial %0d/%0d  MISR=%h COUNT=%0d misr_pass=%b odm_pass=%b changed=%0d",
                             trial,NUM_TRIALS,signature,count,misr_pass,odm_pass,changed);
                release_faults(trial);
            end
        end
    endtask

    initial begin : campaign
        rst = 1;
        start = 0;
        complete = 0;
        failed = 0;
        trial = 0;
        i = 0;
        fd = $fopen(LOG_PATH, "w");
        if (fd == 0) begin
            fail("Could not open the run log");
            disable campaign;
        end
        $display("N=%0d M=%0d L=%0d trials=%0d REF_MISR=%h REF_COUNT=%0d",
                 N, M, L, NUM_TRIALS, dut.REF_MISR, dut.REF_COUNT);
        run_bist(1'b0);
        if (failed) disable campaign;
        $display("Clean baseline verified");
        for (trial = 1; trial <= NUM_TRIALS; trial = trial + 1) begin
            run_bist(1'b1);
            if (failed) disable campaign;
        end
        run_bist(1'b0);
        if (failed) disable campaign;
        $display("Clean recovery verified");
        $fdisplay(fd, "COMPLETE,%0d", NUM_TRIALS);
        $fclose(fd);
        fd = 0;
        complete = 1;
    end
endmodule
