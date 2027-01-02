#!/bin/bash
# Synthesises LOOM and six open-source single-protocol controllers with the same flow and cell
# library, and prints the cell area of each. See area_report.md ("Against dedicated controllers").
# usage: LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib ./compare.sh      (needs yosys and git)
set -e
LIB=${LIB:?set LIB to the IHP sg13cmos5l typical Liberty file}
HERE=$(cd "$(dirname "$0")" && pwd); SRC=$HERE/../src
W=${WORK:-/tmp/loom_compare}; mkdir -p $W; cd $W
get() {  # repo commit
  d=$(basename $1); [ -d $d ] || git clone -q https://github.com/$1 $d
  git -C $d checkout -q $2
}
get alexforencich/verilog-uart 1b867e53af738e4a8bc7c839ca2f1c07f40382dc
get alexforencich/verilog-i2c  a65be4045e898a52e791c6ee71f8f79a7cd2e129
get nandland/spi-master        1ab581969f8ea2f794072a144b55cd74e5a54f34
get freecores/sockit_owm       c962c05043cf9f1140fd0910f992a6775562523a
get ulixxe/usb_cdc             6798bf42d43be81368d4e5e2c26b262b41e9fb6a
get freecores/can              470f0e7ab174dfef01a05f5d5ad01f28f6f4dc17
syn() {  # name top include-dir files...
  name=$1; top=$2; inc=$3; shift 3; f=$(echo "$name" | tr -c 'A-Za-z0-9\n' _)
  yosys -q -p "$PRE read_verilog -sv $DEF -I$inc $*; hierarchy -top $top; synth -flatten -top $top;
               dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; tee -o $W/$f.stat stat -liberty $LIB" \
        > "$W/$f.log" 2>&1
  printf "%-30s %10.0f um2  %5d flip-flops  %5d latches\n" "$name" \
    "$(grep 'Chip area' $W/$f.stat | tail -1 | awk '{print $NF}')" \
    "$(grep -E ' sg13cmos5l_df' $W/$f.stat | awk '{s+=$1} END{print s+0}')" \
    "$(grep -E ' sg13cmos5l_dl' $W/$f.stat | awk '{s+=$1} END{print s+0}')"
}
syn "UART (TX+RX)"          uart        verilog-uart/rtl verilog-uart/rtl/uart*.v
syn "I2C controller"        i2c_master  verilog-i2c/rtl  verilog-i2c/rtl/i2c_master.v
syn "SPI controller"        SPI_Master  spi-master/Verilog/source spi-master/Verilog/source/SPI_Master.v
syn "1-Wire controller"     sockit_owm  sockit_owm/hdl   sockit_owm/hdl/sockit_owm.v
syn "USB FS device engine"  sie         usb_cdc/usb_cdc  usb_cdc/usb_cdc/sie.v usb_cdc/usb_cdc/phy_rx.v usb_cdc/usb_cdc/phy_tx.v
syn "USB FS serial device"  usb_cdc     usb_cdc/usb_cdc  usb_cdc/usb_cdc/*.v
syn "CAN controller"        can_top     can/rtl/verilog  can/rtl/verilog/can_*.v
# LOOM as the chip is built (LOOM_ASIC: register file and FIFOs in IHP latch cells), and with
# the flip-flop storage that simulation uses, for comparison
L="$SRC $SRC/sram_bb.v $SRC/loom_latch_mem.v $SRC/loom_sram.v $SRC/loom_lcu.v $SRC/loom_core.v $SRC/loom_host.v $SRC/tt_um_loom.v"
PRE="read_liberty -lib $LIB;" DEF=-DLOOM_ASIC syn "LOOM (logic only)" tt_um_loom $L
DEF=-DLOOM_FF_STORAGE syn "LOOM, flip-flop storage" tt_um_loom $L
echo "LOOM also has two SRAM macros: 159,440 um2"
