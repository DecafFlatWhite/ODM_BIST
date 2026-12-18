// The four-input example from the original ODM-BIST starter.
module demo (input wire [3:0] x, output wire [1:0] y);
    assign y[1] = x[3] ^ x[2];
    assign y[0] = (x[1] & x[0]) ^ x[3];
endmodule
