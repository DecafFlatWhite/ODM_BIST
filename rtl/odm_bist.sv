// Top module
// 
module odm_bist #(
    parameter integer N = 4, // Num. of CUT in
    parameter integer M = 2, // Num. of CUT out
    parameter integer TEST_LEN = 15, // Num. of test patterns
    parameter [N-1:0] IPG_POLY = 'h3, // Input LFSR feedback polynomial mask
    parameter [N-1:0] IPG_SEED = 'h1, 
    parameter [M-1:0] MISR_POLY = 'h3, // MISR feedback polynomial mask
    
    // For IPG_POLY and MISR_POLY look it up in the table below
    // https://physics.otago.ac.nz/reports/electronics/ETR2012-1.pdf
    parameter integer ADDR_W = (TEST_LEN > 1) ? $clog2(TEST_LEN) : 1,
    parameter integer COUNT_W = $clog2(TEST_LEN+1),
    parameter integer P = 0, // Num. of modifier cubes
    parameter [((P>0)?P:1)*ADDR_W-1:0] MASKS = '0, 
    parameter [((P>0)?P:1)*ADDR_W-1:0] VALUES = '0, 
    parameter [M-1:0] GOLD_MISR = '0, // Fault free MISR signature
    parameter [COUNT_W-1:0] GOLD_COUNT = '0 //Fault free ODM signature
)(
    input  wire clk, rst, start,
    output wire [N-1:0] cut_in,
    input  wire [M-1:0] cut_out,
    output wire busy, done,
    output wire [M-1:0] misr_signature,
    output wire [COUNT_W-1:0] odm_signature,
    output wire misr_pass, odm_pass,
    output wire trace_valid,
    output wire [ADDR_W-1:0] trace_addr,
    output wire trace_q, trace_s, trace_modified
);

    wire init, run, advance, check;
    wire [ADDR_W-1:0] index;
    wire q, s, modified_q;

    bist_controller #(
        .TEST_LEN(TEST_LEN),
        .ADDR_W(ADDR_W)
    ) controller_inst (
        .clk(clk),
        .rst(rst),
        .start(start),
        .init(init),
        .run(run),
        .advance(advance),
        .check(check),
        .index(index),
        .busy(busy),
        .done(done)
    );

    lfsr_ipg #(
        .N(N),
        .POLY(IPG_POLY),
        .SEED(IPG_SEED)
    ) ipg_inst (
        .clk(clk),
        .init(init),
        .advance(advance),
        .cut_in(cut_in)
    );

    misr #(
        .M(M),
        .POLY(MISR_POLY)
    ) misr_inst (
        .clk(clk),
        .init(init),
        .run(run),
        .cut_out(cut_out),
        .signature(misr_signature),
        .q(q)
    );

    modifier #(
        .ADDR_W(ADDR_W),
        .P(P),
        .MASKS(MASKS),
        .VALUES(VALUES)
    ) modifier_inst (
        .index(index),
        .s(s)
    );

    odm_compressor #(
        .COUNT_W(COUNT_W)
    ) compressor_inst (
        .clk(clk),
        .init(init),
        .run(run),
        .q(q),
        .s(s),
        .modified_q(modified_q),
        .odm_signature(odm_signature)
    );

    signature_compare #(
        .M(M),
        .COUNT_W(COUNT_W),
        .GOLD_MISR(GOLD_MISR),
        .GOLD_COUNT(GOLD_COUNT)
    ) compare_inst (
        .clk(clk),
        .init(init),
        .check(check),
        .misr_signature(misr_signature),
        .odm_signature(odm_signature),
        .misr_pass(misr_pass),
        .odm_pass(odm_pass)
    );

    assign trace_valid    = run;
    assign trace_addr     = index;
    assign trace_q        = q;
    assign trace_s        = s;
    assign trace_modified = modified_q;

endmodule
