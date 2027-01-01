"""LOOM instruction set: the single source of truth for the encoding.

Instruction word (32 bits):
    [31:26] op    [25:22] d (delay slots after completion)
    [21:19] a     [18:16] b     [15:0] imm
'a' is usually rd, 'b' usually rs.  Field layouts inside imm depend on the format.
"""

NT = 4            # hardware threads
PMEM = 512        # program words
DMEM = 512        # data / capture words (32 bit)
NPINS = 20        # protocol pins
NQ = 4            # inter-thread channels (queue 4 = this thread's host FIFO)
QDEPTH = 4         # channels
HDEPTH = 2         # host-in / host-out FIFOs (the SPI link needs >= 240 cycles per word)
NEVT = 8
SYNC = 2          # input synchroniser depth (cycles)

# Pin map (see docs/isa.md):
#   p0..p7   uio[7:0]   bidirectional, per-pin output enable
#   p8..p12  ui_in[7:3] input only
#   p13..p19 uo_out[7:1] output only (always driven)
BIDIR = set(range(0, 8))
INPUT_ONLY = set(range(8, 13))
OUTPUT_ONLY = set(range(13, 20))

# name: (opcode, format)
OPS = {
    "NOP": (0x00, "N"),     "HALT": (0x01, "N"),   "LI": (0x02, "RI"),
    "EVSET": (0x03, "E"),   "EVCLR": (0x04, "E"),  "EVWAIT": (0x05, "EW"),
    "LDM": (0x06, "MEM"),   "STM": (0x07, "MEM"),
    "ADDI": (0x08, "RRI"),  "SUBI": (0x09, "RRI"), "ANDI": (0x0A, "RRI"),
    "ORI": (0x0B, "RRI"),   "XORI": (0x0C, "RRI"), "SHLI": (0x0D, "RRI"),
    "SHRI": (0x0E, "RRI"),  "REVI": (0x0F, "RRI"),
    "ADD": (0x10, "RRR"),   "SUB": (0x11, "RRR"),  "AND": (0x12, "RRR"),
    "OR": (0x13, "RRR"),    "XOR": (0x14, "RRR"),  "SHL": (0x15, "RRR"),
    "SHR": (0x16, "RRR"),   "REV": (0x17, "RRR"),
    "JMP": (0x18, "T"),     "CALL": (0x19, "T"),   "RET": (0x1A, "N"),
    "DJNZ": (0x1B, "RT"),   "BEQ": (0x1C, "RRT"),  "BNE": (0x1D, "RRT"),
    "BLT": (0x1E, "RRT"),   "BGE": (0x1F, "RRT"),
    "BEQI": (0x20, "RIT"),  "BNEI": (0x21, "RIT"), "BBS": (0x22, "RBT"),
    "BBC": (0x23, "RBT"),   "BPS": (0x24, "PT"),   "BPC": (0x25, "PT"),
    "BTZ": (0x26, "T"),     "BQE": (0x27, "QT"),
    "PSET": (0x28, "PV"),   "POE": (0x29, "PV"),   "OUTP": (0x2A, "RPW"),
    "INP": (0x2B, "RPW"),   "WAITP": (0x2C, "WP"), "OEP": (0x2D, "RPW"),
    "WAIT": (0x30, "I"),    "WAITR": (0x31, "S"),  "TSET": (0x32, "I"),
    "TSETR": (0x33, "S"),   "TWAIT": (0x34, "N"),  "GETS": (0x35, "GS"),
    "CAP": (0x36, "CAP"),   "CAPSTOP": (0x37, "N"),
    "CFGI": (0x38, "CI"),   "CFG": (0x39, "CR"),   "TX": (0x3A, "TXF"),
    "RX": (0x3B, "RXF"),    "TRX": (0x3C, "TRXF"), "PUSH": (0x3D, "PUSH"),
    "PULL": (0x3E, "PULL"), "PLAY": (0x3F, "PLAY"),
}
BY_CODE = {code: name for name, (code, _) in OPS.items()}

ALU_FUNCS = ["ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR", "REV"]

# CFG register indices (a field)
CFG_PINS, CFG_BRD, CFG_MODE, CFG_POLY_LO, CFG_POLY_HI, CFG_INIT_LO, CFG_INIT_HI, CFG_CRCW = range(8)
CFG_NAMES = {"PINS": 0, "BRD": 1, "MODE": 2, "POLY_LO": 3, "POLY_HI": 4,
             "INIT_LO": 5, "INIT_HI": 6, "CRCW": 7, "AUX": 7}

# MODE bits
M_MSB, M_CLK, M_CPOL, M_CPHA = 1 << 0, 1 << 1, 1 << 2, 1 << 3
M_CODE_SHIFT, M_STUFF_SHIFT, M_K_SHIFT = 4, 6, 8
M_CRC, M_ODD, M_ODC, M_STRETCH, M_INV = 1 << 11, 1 << 12, 1 << 13, 1 << 14, 1 << 15
M_DIFF = M_CPOL   # unclocked modes: the clock pin carries the complement of the data pin
M_EOP = M_CPHA    # with DIFF: a USB end of packet (SE0, SE0, J) after the last queued word
CODE_NRZ, CODE_NRZI, CODE_MAN = 0, 1, 2
STUFF_OFF, STUFF_ONES, STUFF_EQUAL = 0, 1, 2

# GETS indices
S_TID, S_TIMER, S_CRC_LO, S_CRC_HI, S_CAPPTR, S_STATUS, S_PINS_LO, S_PINS_HI, \
    S_CYC_LO, S_CYC_HI, S_EVENTS = range(11)
GETS_NAMES = {"TID": 0, "TIMER": 1, "CRC_LO": 2, "CRC_HI": 3, "CAPPTR": 4, "STATUS": 5,
              "PINS_LO": 6, "PINS_HI": 7, "CYC_LO": 8, "CYC_HI": 9, "EVENTS": 10}
# STATUS bits
ST_CAP, ST_PLAY, ST_CAPFULL, ST_LCU_BUSY, ST_STUFF_ERR, ST_RX_OVR = 1, 2, 4, 8, 16, 32
AUX_RXCONT, AUX_SEAMLESS, AUX_RESYNC = 1 << 8, 1 << 9, 1 << 10

HOSTQ = 4


def encode(op, d=0, a=0, b=0, imm=0):
    code, _ = OPS[op]
    assert 0 <= d < 16 and 0 <= a < 8 and 0 <= b < 8 and 0 <= imm < 65536, (op, d, a, b, imm)
    return (code << 26) | (d << 22) | (a << 19) | (b << 16) | imm


def decode(w):
    return dict(op=BY_CODE.get((w >> 26) & 63, "NOP"), d=(w >> 22) & 15,
                a=(w >> 19) & 7, b=(w >> 16) & 7, imm=w & 0xFFFF)
