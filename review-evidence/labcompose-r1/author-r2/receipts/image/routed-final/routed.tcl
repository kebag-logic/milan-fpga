foreach {tag dcp} [list final8x8 $VALIDATION_STORAGE/labcompose/work/c8f/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp final1x1 $VALIDATION_STORAGE/labcompose/work/c1f/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp] {
  open_checkpoint $dcp
  report_utilization -file $VALIDATION_STORAGE/labcompose/work/routed-final/${tag}_utilization_route.rpt
  close_design
}
