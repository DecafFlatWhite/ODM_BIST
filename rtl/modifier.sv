// THis essentially generate a minimized truth table for the CUT, without having
// the hardware overhead of including the whole circuit.

// output s will be the fault-free CUT output at cycle index specified at input 
// index.
module modifier #(
    parameter integer ADDR_W = 4,
    parameter integer P = 0,
    parameter [((P>0)?P:1)*ADDR_W-1:0] MASKS = '0,
    parameter [((P>0)?P:1)*ADDR_W-1:0] VALUES = '0
)(
    input  wire [ADDR_W-1:0] index,
    output wire s
);

    wire [((P>0)?P:1)-1:0] match_counts;
    genvar i;

    generate
        if (P == 0) begin : no_modifier
            assign match_counts = 0;
        end else begin : modifier_terms
            for (i=0; i<P; i=i+1) begin : cube
                localparam [ADDR_W-1:0] MASK = MASKS[i*ADDR_W +: ADDR_W];
                localparam [ADDR_W-1:0] VALUE = VALUES[i*ADDR_W +: ADDR_W];

                assign match_counts[i] = ((index & MASK) == VALUE);
            end
        end
    endgenerate

    assign s = |match_counts;

endmodule
