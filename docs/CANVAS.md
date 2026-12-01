# AMS Canvas

AMS Canvas 把数字 RTL 模块层次、连接、源码和波形放进一个离线 HTML。报告生成后，可直接用浏览器打开并分享文件。HTML 内嵌波形样本和 RTL 源码。

## 安装

```sh
python -m pip install '.[canvas]'
ams-canvas --help
```

也可运行 `python -m ams_bridge.canvas`。生成架构报告时需要系统安装 [Graphviz](https://graphviz.org/download/)，并让 `dot -V` 可在终端执行。仅生成波形报告时只需要 Python 依赖。

## 从 Bridge 作业生成报告

```sh
ams-canvas job JOB --view canvas-view.json -o runs/canvas/report.html
```

`JOB` 是现有作业目录或 `job.json`。命令核对作业的输入指纹与冻结清单，用清单内的 RTL 展开数字层次，并用 Bridge 读回该作业的波形。保留作业引用的 prepared 目录及其 `inputs`。省略 `-o` 时，输出到 `runs/canvas/<run-id>.html`。

```json
{
  "files": ["rtl/top.sv", "rtl/core.sv"],
  "top": "top",
  "includes": ["rtl/include"],
  "defines": ["SIMULATION=1"],
  "parameters": ["WIDTH=8", "top.u_core.MODE=1"],
  "wave_root": "tb.dut",
  "aliases": {"top.clk": "tb.probe.clk"}
}
```

- `files` 和 `top` 必填。源码和 include 路径相对于冻结的 `inputs` 目录。文件列表需包含展开数字顶层所需的设计单元，编译宏和参数应与该作业一致。
- `wave_root` 对应仿真中的数字顶层路径，例如 `top.u_core.valid` 会匹配 `tb.dut.u_core.valid`。独立镜像探针可用 `aliases` 逐条绑定完整 RTL 信号名和完整记录名。没有匹配的记录时页面只显示状态。
- 默认读回作业声明的曲线。可用 `--request REQUEST.json` 传入已有的 Bridge `operation: "read"` 查询，选择源、信号或时间窗口。读取已缓存或已收集的数据可离线完成。未缓存的原生数据可能需要 Bridge 访问服务器做转换。参见 [波形接口](WAVEFORMS.md)。
- 页面分别显示仿真状态和波形读回状态。有实际采样时才显示曲线。页面能区分已保存但未加载、读回失败、未记录和记录范围未知的信号。波形缺失时仍能查看架构和源码。

## 查看本地 RTL 和波形

```sh
ams-canvas arch examples/canvas/stream.sv --top stream_top -o runs/canvas/stream.html
ams-canvas wave --result read-results.json -o runs/canvas/waves.html
```

`arch` 接受 Verilog 或 SystemVerilog，支持 `-I`、`-D`、`-G` 传入 include 目录、宏和参数覆盖。架构来自 Slang 展开的数字 RTL，模块内可以追踪信号的赋值、条件和事件依赖。

`arch` 和 `wave` 都支持 `--result`（带样本的 Bridge JSON）、`--job`（现有作业）和 `--raw`（本地 VCD、ASCII PSF 或 VCSV）。`arch` 可用 `--wave-root` 配置层次前缀。只生成波形时，可用 `--signal` 或 `--source` 缩小范围。

用 [stream 示例](../examples/canvas) 生成 VCD 并验证信号联动。这组命令还需要 Icarus Verilog。

```sh
mkdir -p runs/canvas
iverilog -g2012 -s stream_tb -o runs/canvas/stream.vvp examples/canvas/stream.sv examples/canvas/stream_tb.sv
vvp runs/canvas/stream.vvp
ams-canvas arch examples/canvas/stream.sv --top stream_top --raw runs/canvas/stream.vcd --wave-root stream_tb.dut -o runs/canvas/stream.html
```

在 PowerShell 中用 `New-Item -ItemType Directory -Force runs/canvas` 创建输出目录。

## 操作画布

- 双击模块进入下一层，在模块属性中选择 **View source** 查看和搜索源码。在叶子模块选中 pin，可沿 **Internal RTL** 追踪驱动。
- 拖动模块按网格对齐。圆头 pin 默认左进右出，粗线表示总线。**Choose pins** 可选择始终显示的 pin，**Fold pins** 恢复折叠状态。
- 选中 pin 或导线会高亮相关连线。走线默认正交并避开符号及 pin，也可切换到 **Polyline** 添加拐点。**Save HTML** 保存当前布局。
- 有样本的信号可点 **View waveform**，查看波形、原始样本和 CSV。数字总线保留四态位串和源事件顺序。
