// Consider the K-Map for a existing Boolean function, 

module misr #(
    parameter integer M = 2,
    parameter [M-1:0] POLY = 'h3
)(
    input  wire clk,
    input  wire init,
    input  wire run,
    input  wire [M-1:0] cut_out,
    output reg  [M-1:0] signature,
    output wire q
);

    assign q = signature[M-1];

    always @(posedge clk) begin
        if (init)
            signature <= 0;
        else if (run)
            signature <= (signature << 1)
                       ^ (q ? POLY : {M{1'b0}})
                       ^ cut_out;
    end

endmodule
