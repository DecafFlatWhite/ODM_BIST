// The first input goes to x[7:0] and the second goes to x[15:8].
module adder(a, b, sum);
    input [7:0] a, b;
    output [7:0] sum;
    assign sum = a + b;
endmodule
