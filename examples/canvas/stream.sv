module stream_lane (
    input  logic clk, rst_n, en, sel,
    input  logic [3:0] a, b,
    output logic [3:0] q
);
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) q <= '0;
        else if (en) q <= sel ? a : b;
endmodule

module stream_top #(parameter int LANES = 2) (
    input  logic clk, rst_n, en, sel,
    input  logic [LANES*4-1:0] a, b,
    output logic [LANES*4-1:0] q
);
    genvar i;
    for (i = 0; i < LANES; i = i + 1) begin : lane
        stream_lane u_lane (
            .clk(clk), .rst_n(rst_n), .en(en), .sel(sel),
            .a(a[i*4+:4]), .b(b[i*4+:4]), .q(q[i*4+:4])
        );
    end
endmodule
