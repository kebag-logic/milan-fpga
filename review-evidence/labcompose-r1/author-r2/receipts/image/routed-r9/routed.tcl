foreach {tag dcp} [list a877d8x8 $VALIDATION_STORAGE/labcompose/work/c8j/build_ExtraPostPlacementOpt/gateware/alinx_ax7101_route.dcp a877d1x1 $VALIDATION_STORAGE/labcompose/work/c1j/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp r9_8x8 $VALIDATION_STORAGE/labcompose/work/c8k/build_ExtraPostPlacementOpt/gateware/alinx_ax7101_route.dcp r9_1x1 $VALIDATION_STORAGE/labcompose/work/c1k/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp] {
  open_checkpoint $dcp
  report_utilization -file $VALIDATION_STORAGE/labcompose/work/routed-r9/${tag}_utilization_route.rpt
  report_utilization -hierarchical -file $VALIDATION_STORAGE/labcompose/work/routed-r9/${tag}_utilization_hierarchical_route.rpt
  close_design
}
