# Y86-64 顺序处理器模拟器

使用 Python 3 标准库实现 CS:APP 第四章的 Y86-64 顺序处理器。模拟器从标准输入读取 `.yo` 机器码，输出 JSON 数组，记录每个时钟周期结束时的 PC、寄存器、条件码、非零内存字和处理器状态。

## 运行测试

在仓库根目录执行以下命令。课程评测脚本会逐一运行 `test/` 下的程序，并与 `answer/` 中的标准结果比对。

```sh
python test.py --bin "python cpu.py"
```

## 运行单个程序

在 PowerShell 中运行数组求和示例。

```powershell
Get-Content test/asum.yo | python cpu.py
```

在 Bash 或 Windows CMD 中可直接重定向输入。

```sh
python cpu.py < test/asum.yo
```

## 代码结构

`cpu.py` 中的 `Y86Simulator.run()` 按顺序调用六个阶段。

| 阶段 | 方法 | 主要操作 |
| --- | --- | --- |
| 取指 | `fetch` | 读取指令和操作数编码，计算顺序地址 |
| 译码 | `decode` | 读取源寄存器 |
| 执行 | `execute` | 计算运算结果或有效地址，更新条件码，判断条件 |
| 访存 | `memory_stage` | 读取或写入内存 |
| 写回 | `write_back` | 将运算结果和访存结果写入寄存器 |
| 更新 PC | `update_pc` | 根据指令和分支条件选择下一条指令地址 |

取指时遇到停机、非法指令或地址越界，模拟器记录状态后停止。访存时发生地址越界，当前指令仍执行写回，随后停止，PC 保持不变。
