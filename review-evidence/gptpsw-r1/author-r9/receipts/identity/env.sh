# Environment for the gPTP integration lane's firmware, image and harness runs (sourced): the product LiteX venv,
# the pinned RV32 SDK, the pinned Verilator, sv2v and make, the hash seed, the offline CPU generator (as lane 977's).
V=$VALIDATION_TOOLS/pinned-verilator-5.050
export PATH=$WORKSPACE_HOME/litex-milan/venv/bin:$WORKSPACE_HOME/br-milan-rv32/host/bin:$V:$VALIDATION_TOOLS/sv2v-v0.0.12:$VALIDATION_STORAGE/scratch/a662/make43/bin:/usr/local/sbin:/usr/local/bin:/usr/bin:/bin
export VERILATOR=$V/verilator PYTHONHASHSEED=0 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export LITEX_ENV_CC_TRIPLE=riscv32-buildroot-linux-gnu
export COURSIER_MODE=offline SBT_OPTS=-Dsbt.offline=true
export TMPDIR=$VALIDATION_STORAGE/gptpsw-int/tmp
