import sys
import json
import struct

AOK, HLT, ADR, INS = 1, 2, 3, 4

RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI = 0, 1, 2, 3, 4, 5, 6, 7
R8, R9, R10, R11, R12, R13, R14, RNONE = 8, 9, 10, 11, 12, 13, 14, 15

I_HALT, I_NOP, I_RRMOVQ, I_IRMOVQ = 0, 1, 2, 3
I_RMMOVQ, I_MRMOVQ, I_ALU, I_JMP = 4, 5, 6, 7
I_CALL, I_RET, I_PUSHQ, I_POPQ = 8, 9, 10, 11

class Y86Simulator:
    def __init__(self, mem_size=8192):
        self.REG_NAMES = {
            0: "rax", 1: "rcx", 2: "rdx", 3: "rbx", 4: "rsp", 5: "rbp", 6: "rsi", 7: "rdi",
            8: "r8", 9: "r9", 10: "r10", 11: "r11", 12: "r12", 13: "r13", 14: "r14"
        }
        self.mem_size = mem_size
        self.memory = bytearray(mem_size)
        self.PC = 0
        self.STAT = AOK

        self.REG = {i: 0 for i in range(15)}
        # 15 是“无寄存器”哨兵，不是第 16 个真实寄存器；写回时跳过它。
        self.REG[RNONE] = 0

        self.CC = {"ZF": 1, "SF": 0, "OF": 0}

        self.icode = I_NOP
        self.ifun = 0
        self.rA = RNONE
        self.rB = RNONE
        # valC：立即数/位移/跳转目标；valP：顺序后继地址。
        self.valC = 0
        self.valP = 0
        # valA/valB：源寄存器旧值；valE：ALU 结果；valM：内存读出值。
        self.valA = 0
        self.valB = 0
        self.valE = 0
        self.valM = 0
        self.Cnd = False

        self.trace = []

    def to_signed64(self, val):
        """将无符号 64 位整数截断并转换为有符号补码整数"""
        val = val & 0xFFFFFFFFFFFFFFFF
        if val & 0x8000000000000000:
            val -= 0x10000000000000000
        return val

    def sign_extend(self, val, bits=64):
        """将指定位数的无符号整数转换为补码有符号整数"""
        sign_bit = 1 << (bits - 1)
        return (val & (sign_bit - 1)) - (val & sign_bit)

    def uint64(self, val):
        """将数值截断为 64 位无符号整数"""
        return val & 0xFFFFFFFFFFFFFFFF

    def read_mem(self, addr, size):
        """从指定内存地址读取指定字节数的数据，若地址越界则触发 ADR 异常"""
        # 检查整个访问区间，不要求 8 字节对齐；失败返回的 0 仍可能被写回。
        if addr < 0 or addr + size > self.mem_size:
            self.STAT = ADR
            return 0
        data = self.memory[addr : addr+size]
        if size == 1:
            return data[0]
        elif size == 8:
            return struct.unpack('<Q', data)[0]
        return 0

    def write_mem(self, addr, size, val):
        """将数据写入指定的内存地址，若地址越界则触发 ADR 异常"""
        if addr < 0 or addr + size > self.mem_size:
            self.STAT = ADR
            return
        if size == 8:
            self.memory[addr : addr+size] = struct.pack('<Q', self.uint64(val))

    def check_cond(self, ifun):
        """根据当前条件码寄存器，判断跳转或条件传送是否满足"""
        # ifun 0..6：无条件、<=、<、==、!=、>=、>。
        # 有符号比较用 SF ^ OF 修正溢出对符号位的影响。
        zf, sf, of = self.CC["ZF"], self.CC["SF"], self.CC["OF"]
        if ifun == 0: return True
        if ifun == 1: return (sf ^ of) | zf
        if ifun == 2: return sf ^ of
        if ifun == 3: return zf
        if ifun == 4: return not zf
        if ifun == 5: return not (sf ^ of)
        if ifun == 6: return not (sf ^ of) and not zf
        return False


    def fetch(self):
        """取指并计算顺序执行地址 valP。"""
        self.rA = self.rB = RNONE
        self.valC = self.valP = self.valA = self.valB = 0
        self.valE = self.valM = 0
        self.Cnd = False
        if self.PC < 0 or self.PC >= self.mem_size:
            self.STAT = ADR
            return

        byte0 = self.read_mem(self.PC, 1)
        if self.STAT != AOK: return

        # 首字节高 4 位为指令类别 icode，低 4 位为操作/条件 ifun。
        self.icode = byte0 >> 4
        self.ifun = byte0 & 0x0F

        if not I_HALT <= self.icode <= I_POPQ:
            self.STAT = INS
            return

        valid_ifun = (
            self.ifun <= 6 if self.icode in (I_RRMOVQ, I_JMP)
            else self.ifun <= 3 if self.icode == I_ALU
            else self.ifun == 0
        )
        if not valid_ifun:
            self.STAT = INS
            return
        if self.icode == I_HALT:
            self.STAT = HLT
            return

        need_reg = self.icode in (
            I_RRMOVQ, I_IRMOVQ, I_RMMOVQ, I_MRMOVQ, I_ALU, I_PUSHQ, I_POPQ,
        )
        need_valC = self.icode in (I_IRMOVQ, I_RMMOVQ, I_MRMOVQ, I_JMP, I_CALL)
        cursor = self.PC + 1
        if need_reg:
            reg_byte = self.read_mem(cursor, 1)
            if self.STAT != AOK:
                return
            self.rA, self.rB = reg_byte >> 4, reg_byte & 0x0F
            cursor += 1
            if self.icode == I_IRMOVQ:
                valid_registers = self.rA == RNONE and self.rB < RNONE
            elif self.icode in (I_PUSHQ, I_POPQ):
                valid_registers = self.rA < RNONE and self.rB == RNONE
            else:
                valid_registers = self.rA < RNONE and self.rB < RNONE
            if not valid_registers:
                self.STAT = INS
                return
        if need_valC:
            self.valC = self.read_mem(cursor, 8)
            if self.STAT != AOK:
                return
            cursor += 8
        self.valP = cursor

    def decode(self):
        """译码并读取源寄存器，包括栈操作隐式使用的 %rsp。"""
        srcA = RNONE
        srcB = RNONE

        if self.icode in (I_RRMOVQ, I_RMMOVQ, I_ALU, I_PUSHQ):
            srcA = self.rA
        elif self.icode in (I_POPQ, I_RET):
            srcA = RSP
        if self.icode in (I_RMMOVQ, I_MRMOVQ, I_ALU):
            srcB = self.rB
        elif self.icode in (I_PUSHQ, I_POPQ, I_CALL, I_RET):
            srcB = RSP

        # 捕获旧值：pushq %rsp 保存此处的 valA，而非 execute 得到的新栈指针。
        self.valA = 0 if srcA == RNONE else self.REG[srcA]
        self.valB = 0 if srcB == RNONE else self.REG[srcB]

    def execute(self):
        """执行 ALU 运算并判断传送或跳转条件。"""
        self.valE = 0
        self.Cnd = False

        aluA = 0
        aluB = 0

        if self.icode in (I_RRMOVQ, I_ALU):
            aluA = self.valA
        elif self.icode in (I_IRMOVQ, I_RMMOVQ, I_MRMOVQ):
            aluA = self.valC
        elif self.icode in (I_PUSHQ, I_CALL):
            aluA = -8
        elif self.icode in (I_POPQ, I_RET):
            aluA = 8

        if self.icode in (I_RMMOVQ, I_MRMOVQ, I_ALU, I_PUSHQ, I_POPQ, I_CALL, I_RET):
            aluB = self.valB

        if self.icode == I_ALU:
            # 使用无界有符号数学结果判 OF，存入寄存器的结果再截断为 64 位。
            signedA, signedB = self.sign_extend(aluA), self.sign_extend(aluB)
            if self.ifun == 0:
                mathematical = signedB + signedA
            elif self.ifun == 1:
                # subq rA,rB 的方向是“目的旧值减源值”，不是 A-B。
                mathematical = signedB - signedA
            elif self.ifun == 2:
                mathematical = aluB & aluA
            else:
                mathematical = aluB ^ aluA
            self.valE = self.uint64(mathematical)
            self.CC = {
                "ZF": int(self.valE == 0),
                "SF": int(bool(self.valE & (1 << 63))),
                "OF": int(self.ifun < 2 and not (-(1 << 63) <= mathematical < (1 << 63))),
            }
        else:
            # 传送、有效地址和栈指针计算不改 CC；最终地址仍须在访存时检查。
            self.valE = self.uint64(aluB + aluA)

        if self.icode in (I_RRMOVQ, I_JMP):
            self.Cnd = bool(self.check_cond(self.ifun))

    def memory_stage(self):
        """访存，读写一个 8 字节的字。"""
        self.valM = 0

        if self.icode in (I_RMMOVQ, I_PUSHQ):
            self.write_mem(self.valE, 8, self.valA)
        elif self.icode == I_CALL:
            # call 压入 valP（返回地址），不是调用目标 valC。
            self.write_mem(self.valE, 8, self.valP)
        elif self.icode == I_MRMOVQ:
            self.valM = self.read_mem(self.valE, 8)
        elif self.icode in (I_POPQ, I_RET):
            # popq 和 ret 从旧栈顶 valA 读取，valE 已经加了 8。
            self.valM = self.read_mem(self.valA, 8)

    def write_back(self):
        """写回 ALU 结果和内存读取值。"""
        dstE = RNONE
        dstM = RNONE

        if self.icode in (I_IRMOVQ, I_ALU):
            dstE = self.rB
        elif self.icode == I_RRMOVQ and self.Cnd:
            dstE = self.rB
        elif self.icode in (I_PUSHQ, I_POPQ, I_CALL, I_RET):
            dstE = RSP
        if self.icode in (I_MRMOVQ, I_POPQ):
            dstM = self.rA

        if dstE != RNONE:
            self.REG[dstE] = self.uint64(self.valE)
        # M 结果后写，保证 popq %rsp 以内存弹出值为最终值。
        if dstM != RNONE:
            self.REG[dstM] = self.uint64(self.valM)

    def update_pc(self):
        """选择下一条指令的地址。"""
        # 跳转目标为绝对地址，不能再次加上当前 PC。
        if self.icode == I_CALL or (self.icode == I_JMP and self.Cnd):
            self.PC = self.valC
        elif self.icode == I_RET:
            self.PC = self.valM
        else:
            self.PC = self.valP

    def dump_state(self):
        """将当前状态转存为字典"""
        mem_dump = {}
        for addr in range(0, self.mem_size, 8):
            val = struct.unpack('<q', self.memory[addr:addr+8])[0]
            if val != 0:
                mem_dump[str(addr)] = val

        state = {
            "CC": dict(self.CC),
            "MEM": mem_dump,
            "PC": self.PC,
            "REG": {self.REG_NAMES[k]: self.to_signed64(v) for k, v in sorted(self.REG.items()) if k != RNONE},
            "STAT": self.STAT
        }
        self.trace.append(state)

    def load_program(self, file_obj):
        """将 .yo 文件中的机器码加载到内存。"""
        for line in file_obj:
            idx = line.find('|')
            code_part = line[:idx].strip() if idx != -1 else line.strip()
            if not code_part: continue
            if ':' in code_part:
                addr_str, data_str = code_part.split(':', 1)
                addr_str, data_str = addr_str.strip(), data_str.strip()
                if addr_str and data_str:
                    addr = int(addr_str, 16)
                    data_bytes = bytes.fromhex(data_str)
                    for i, b in enumerate(data_bytes):
                        if addr + i < len(self.memory):
                            self.memory[addr + i] = b

    def run(self):
        """主循环：时钟步进"""
        while self.STAT == AOK:
            self.fetch()
            if self.STAT != AOK:
                self.dump_state()
                break

            self.decode()
            self.execute()
            self.memory_stage()

            # 访存触发 ADR 后仍需写回，但不再更新 PC。
            self.write_back()

            if self.STAT != AOK:
                self.dump_state()
                break

            self.update_pc()
            self.dump_state()

        print(json.dumps(self.trace, indent=4))

if __name__ == "__main__":
    sim = Y86Simulator()
    sim.load_program(sys.stdin)
    sim.run()
