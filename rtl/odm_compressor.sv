// Count the number of cycles that s and q is not the same
module odm_compressor #(
    parameter integer COUNT_W = 4
)(
    input  wire clk,
    input  wire init,
    input  wire run,
    input  wire q,
    input  wire s,
    output wire modified_q,
    output reg  [COUNT_W-1:0] odm_signature
);

    assign modified_q = q ^ s;

    always @(posedge clk) begin
        if (init)
            odm_signature <= 0;
        else if (run && modified_q)
            odm_signature <= odm_signature + 1'b1;
    end

endmodule
