module bist_controller #(
    parameter integer TEST_LEN = 15,
    parameter integer ADDR_W = (TEST_LEN > 1) ? $clog2(TEST_LEN) : 1
)(
    input  wire clk,
    input  wire rst,
    input  wire start,
    output wire init,
    output wire run,
    output wire advance,
    output wire check,
    output reg  [ADDR_W-1:0] index,
    output wire busy,
    output reg  done
);

    localparam [1:0] IDLE = 2'd0,
                     RUN = 2'd1,
                     CHECK = 2'd2;
    localparam integer LAST_INTEGER = TEST_LEN - 1;
    localparam [ADDR_W-1:0] LAST = LAST_INTEGER[ADDR_W-1:0];

    reg [1:0] state;

    assign init    = rst || ((state == IDLE) && start);
    assign run     = (state == RUN);
    assign advance = run && (index != LAST);
    assign check   = (state == CHECK);
    assign busy    = (state != IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            index <= 0;
            done <= 1'b0;
        end else begin
            done <= 1'b0;
            case (state)
                IDLE: if (start) begin
                    index <= 0;
                    state <= RUN;
                end
                RUN: begin
                    if (index == LAST)
                        state <= CHECK;
                    else
                        index <= index + 1'b1;
                end
                CHECK: begin
                    done <= 1'b1;
                    state <= IDLE;
                end
                default: state <= IDLE;
            endcase
        end
    end

endmodule
