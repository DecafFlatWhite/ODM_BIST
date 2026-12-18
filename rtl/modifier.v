module modifier #(
    parameter integer ADDR_W = 4,
    parameter integer P = 0,
    parameter [((P>0)?P:1)*ADDR_W-1:0] MASKS = 0,
    parameter [((P>0)?P:1)*ADDR_W-1:0] VALUES = 0
)(
    input  wire [ADDR_W-1:0] index,
    output wire s
);

    wire [((P>0)?P:1)-1:0] cube_hits;
    genvar i;

    generate
        if (P == 0) begin : no_modifier
            assign cube_hits = 0;
        end else begin : modifier_terms
            for (i=0; i<P; i=i+1) begin : cube
                localparam [ADDR_W-1:0] MASK = MASKS[i*ADDR_W +: ADDR_W];
                localparam [ADDR_W-1:0] VALUE = VALUES[i*ADDR_W +: ADDR_W];

                assign cube_hits[i] = ((index & MASK) == VALUE);
            end
        end
    endgenerate

    assign s = |cube_hits;

endmodule
