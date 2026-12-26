run:
	verilator --cc --exe --build -j 8 --top-module ifg_wrap -Wno-fatal \
	  -CFLAGS "-std=c++17 -O2 -Wall -Wextra" ../../../hdl/common/tx_ifg_gasket.sv ifg_wrap.sv sim_main.cpp -o Vifg
	./obj_dir/Vifg
