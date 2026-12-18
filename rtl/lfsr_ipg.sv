// Basic LFSR
module lfsr_ipg #(
    parameter integer N = 4,
    parameter [N-1:0] POLY = 'h3,
    parameter [N-1:0] SEED = 'h1
)(
    input  wire clk,
    input  wire init,
    input  wire advance,
    output reg  [N-1:0] cut_in
);

    always @(posedge clk) begin
        if (init)
            cut_in <= SEED;
        else if (advance)
            cut_in <= (cut_in << 1)
                    ^ (cut_in[N-1] ? POLY : {N{1'b0}});
    end

endmodule
