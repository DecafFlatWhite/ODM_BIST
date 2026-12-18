module signature_compare #(
    parameter integer M = 2,
    parameter integer COUNT_W = 4,
    parameter [M-1:0] GOLD_MISR = '0,
    parameter [COUNT_W-1:0] GOLD_COUNT = '0
)(
    input  wire clk,
    input  wire init,
    input  wire check,
    input  wire [M-1:0] misr_signature,
    input  wire [COUNT_W-1:0] odm_signature,
    output reg  misr_pass,
    output reg  odm_pass
);

    always @(posedge clk) begin
        if (init) begin
            misr_pass <= 1'b0;
            odm_pass <= 1'b0;
        end else if (check) begin
            misr_pass <= (misr_signature == GOLD_MISR);
            odm_pass <= (odm_signature == GOLD_COUNT);
        end
    end

endmodule
