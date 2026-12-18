`timescale 1ns/1ps
// Simulation only. The .do driver compiles this same bench for all three stages.
// FAULT SITE: edit only the next definition, then run "do run_demo.do fault".
// Use one scalar net or one wire bit. For an internal net, replace the entire
// path with dut.u_wrapper.u_cut.NAME using the actual instance and signal names.
`define ODM_FAULT_NET dut.cut_out[0]

module tb_demo;
    `include "bist_config.vh"

    reg clk, rst, start, complete, failed;
    wire busy, done, misr_pass, odm_pass;
    wire [M-1:0] signature;
    wire [COUNT_W-1:0] count;
    wire [ADDR_W-1:0] addr;
    wire valid, q, s, modified;
    reg [COUNT_W-1:0] expected_count;
    integer i, fd, k;

`ifdef ODM_FAULT
    // Only this simulation stores raw inputs and outputs. The RTL is unchanged.
    localparam integer TRIALS = 4;
    reg [N-1:0] clean_in [0:L-1];
    reg [M-1:0] clean_out [0:L-1];
    integer first_diff, changed;
`else
    localparam integer TRIALS = 1;
`endif

    bist_top dut (
        .clk(clk), .rst(rst), .start(start), .busy(busy), .done(done),
        .misr_signature(signature), .odm_signature(count),
        .misr_pass(misr_pass), .odm_pass(odm_pass),
        .trace_valid(valid), .trace_addr(addr),
        .trace_q(q), .trace_s(s), .trace_modified(modified)
    );

    // Leave done and the last result visible in ModelSim after run -all.
    initial begin
        clk = 0;
        #5;
        while (!complete && !failed) begin
            clk = ~clk;
            #5;
        end
    end

    task fail;
        input [8*100-1:0] reason;
        begin
            failed = 1;
            $display("FAIL trial %0d sample %0d - %0s", k, i, reason);
            if (fd != 0) begin
                $fclose(fd);
                fd = 0;
            end
            if (!$test$plusargs("ODM_AUTO")) $finish;
        end
    endtask

    // Trial 0 is clean. In the fault build, trials 1 and 2 are stuck low
    // and stuck high. Trial 3 must reproduce trial 0 after both releases.
    task run_bist;
        begin
            rst = 1;
            start = 0;
            expected_count = 0;
            i = 0;
            repeat (2) @(negedge clk);
            if ({busy,valid,done} !== 3'b000) begin
                fail("Expected idle after reset");
                disable run_bist;
            end
            rst = 0;
`ifdef ODM_FAULT
            first_diff = -1;
            changed = 0;
            if (k == 1) force `ODM_FAULT_NET = 1'b0;
            if (k == 2) force `ODM_FAULT_NET = 1'b1;
`endif
            start = 1;
            @(negedge clk);
            start = 0;

            // Sample the pre-update MISR, just as the ODM counter does.
            for (i = 0; i < L; i = i + 1) begin
                @(posedge clk);
                if ({busy,valid,done} !== 3'b110 || addr !== i[ADDR_W-1:0]) begin
                    fail("Missing capture or wrong sample address");
                    disable run_bist;
                end
                if ((^{dut.cut_in,dut.cut_out,signature,count,q,s,modified}) === 1'bx ||
                    (i == 0 && dut.cut_in !== IPG_SEED)) begin
                    fail("Unknown data or incorrect first stimulus");
                    disable run_bist;
                end
                if (q !== signature[M-1] || modified !== (q ^ s) || count !== expected_count) begin
                    fail("Unexpected quotient, XOR or count");
                    disable run_bist;
                end
                if (modified) expected_count = expected_count + 1'b1;
`ifdef ODM_CALIBRATE
                if (s !== 1'b0) begin
                    fail("The modifier must be disabled during calibration");
                    disable run_bist;
                end
                $fdisplay(fd, "TRACE,%0d,%0d", addr, q);
`elsif ODM_FAULT
                // The leading 1 also catches accidentally forcing a whole bus.
                if ((k == 1 || k == 2) &&
                    {1'b1,`ODM_FAULT_NET} !== {1'b1,(k == 2)}) begin
                    fail("Expected one forced net bit. Check ODM_FAULT_NET");
                    disable run_bist;
                end
                if (k == 0) begin
                    clean_in[i] = dut.cut_in;
                    clean_out[i] = dut.cut_out;
                end else begin
                    if (dut.cut_in !== clean_in[i]) begin
                        fail("Fault changed the test stimulus");
                        disable run_bist;
                    end
                    if (dut.cut_out !== clean_out[i]) begin
                        if (changed == 0) first_diff = i;
                        changed = changed + 1;
                    end
                end
`endif
            end

            @(negedge clk);
            if ({busy,valid,done} !== 3'b100) begin
                fail("Expected CHECK after the last capture");
                disable run_bist;
            end
            @(negedge clk);
            if ({busy,valid,done} !== 3'b001 || count !== expected_count ||
                (^{signature,count,misr_pass,odm_pass}) === 1'bx) begin
                fail("Invalid completion, count, signature or pass flag");
                disable run_bist;
            end
`ifndef ODM_CALIBRATE
            if (misr_pass !== (signature == dut.REF_MISR) ||
                odm_pass !== (count == dut.REF_COUNT)) begin
                fail("Pass flags disagree with the fixed reference values");
                disable run_bist;
            end
`endif

`ifdef ODM_FAULT
            if (k == 1 || k == 2) begin
                if (changed == 0 && {misr_pass,odm_pass} !== 2'b11) begin
                    fail("Signature changed with no raw output change");
                    disable run_bist;
                end
                $display("SA%0d  FINAL=%h COUNT=%0d misr_pass=%b odm_pass=%b changed=%0d",
                         k-1, signature, count, misr_pass, odm_pass, changed);
                $fdisplay(fd,"%0d,%0d,%0d,%h,%0d,%b,%b",
                          k-1, first_diff, changed, signature, count, misr_pass, odm_pass);
                release `ODM_FAULT_NET;
            end else begin
                if (changed != 0 || {misr_pass,odm_pass} !== 2'b11) begin
                    fail("Clean baseline or recovery check failed");
                    disable run_bist;
                end
                if (k == 0) $display("Clean baseline verified");
                else $display("Clean recovery verified");
            end
`else
            $display("FINAL,%h", signature);
            $display("COUNT,%0d", count);
`ifdef ODM_CALIBRATE
            $fdisplay(fd, "FINAL,%h", signature);
            $fclose(fd);
            fd = $fopen("generated/raw.ok", "w");
`else
            if ({misr_pass,odm_pass} !== 2'b11) begin
                fail("Golden configuration mismatch");
                disable run_bist;
            end
            $display("PASS: both signatures match");
            fd = $fopen("generated/verified.ok", "w");
`endif
            if (fd == 0) begin
                fail("Cannot write clean completion file");
                disable run_bist;
            end
            $fdisplay(fd,"PASS,%0d,%0h,%0d,%0d", L, signature, count, dut.MOD_P);
`endif
        end
    endtask

    initial begin : test
        complete = 0;
        failed = 0;
        rst = 1;
        start = 0;
        fd = 0;
        i = 0;
        k = 0;
        $display("ODM setup N=%0d M=%0d L=%0d P=%0d IPG=%h SEED=%h MISR=%h",
                 N, M, L, dut.MOD_P, IPG_POLY, IPG_SEED, MISR_POLY);
`ifdef ODM_CALIBRATE
`ifdef ODM_FAULT
        fail("Calibration and fault injection are mutually exclusive");
        disable test;
`endif
        fd = $fopen("generated/golden.log", "w");
        if (fd == 0) begin
            fail("Cannot write golden.log");
            disable test;
        end
        $fdisplay(fd,"META,%0d,%0d",L,M);
`elsif ODM_FAULT
        fd = $fopen("generated/fault.tmp", "w");
        if (fd == 0) begin
            fail("Cannot write fault results");
            disable test;
        end
`endif
        for (k = 0; k < TRIALS; k = k + 1) begin
            run_bist;
            if (failed) disable test;
        end
`ifdef ODM_FAULT
        $fdisplay(fd,"COMPLETE");
`endif
        $fclose(fd);
        fd = 0;
        complete = 1;
        if (!$test$plusargs("ODM_AUTO")) $finish;
    end

    initial begin
        #(64'd10 * ({32'b0,L[31:0]} + 64'd10) * TRIALS);
        if (!complete && !failed) fail("Timeout");
    end
endmodule

`undef ODM_FAULT_NET
