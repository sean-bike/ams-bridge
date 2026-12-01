`timescale 1ns/1ps

module stream_tb;
    logic clk = 0, rst_n = 0, en = 0, sel = 0;
    logic [7:0] a = 8'h12, b = 8'h34;
    wire [7:0] q;

    stream_top dut (.*);
    always #5 clk = ~clk;

    initial begin
        $dumpfile("runs/canvas/stream.vcd");
        $dumpvars(0, stream_tb);
        #7 rst_n = 1;
        #3 en = 1;
        #7 a = 8'h56; b = 8'b10xz_0101;
        #5 sel = 1;
        #13 a = 8'h78; sel = 0;
        #15 $finish;
    end
endmodule
