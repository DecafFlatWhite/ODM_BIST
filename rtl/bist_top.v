// Configuration is shared by simulation and synthesis.
// The build tool embeds the two headers in the portable handoff file.
module bist_top (
    clk, rst, start, busy, done,
    misr_signature, odm_signature, misr_pass, odm_pass,
    trace_valid, trace_addr, trace_q, trace_s, trace_modified
);
    `include "bist_config.vh"
    `include "modifier_config.vh"

    input  wire clk, rst, start;
    output wire busy, done, misr_pass, odm_pass;
    output wire [M-1:0] misr_signature;
    output wire [COUNT_W-1:0] odm_signature;
    output wire trace_valid, trace_q, trace_s, trace_modified;
    output wire [ADDR_W-1:0] trace_addr;

    wire [N-1:0] cut_in;
    wire [M-1:0] cut_out;

    cut_wrapper u_wrapper (.x(cut_in), .y(cut_out));

    odm_bist #(
        .N(N), .M(M), .TEST_LEN(L),
        .IPG_POLY(IPG_POLY), .IPG_SEED(IPG_SEED), .MISR_POLY(MISR_POLY),
        .ADDR_W(ADDR_W), .COUNT_W(COUNT_W),
        .P(MOD_P), .MASKS(MOD_MASKS), .VALUES(MOD_VALUES),
        .GOLD_MISR(REF_MISR), .GOLD_COUNT(REF_COUNT)
    ) u_bist (
        .clk(clk), .rst(rst), .start(start),
        .cut_in(cut_in), .cut_out(cut_out),
        .busy(busy), .done(done),
        .misr_signature(misr_signature), .odm_signature(odm_signature),
        .misr_pass(misr_pass), .odm_pass(odm_pass),
        .trace_valid(trace_valid), .trace_addr(trace_addr),
        .trace_q(trace_q), .trace_s(trace_s), .trace_modified(trace_modified)
    );
endmodule
