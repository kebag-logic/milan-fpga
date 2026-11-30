foreach {tag dcp} [list final8x8 $VALIDATION_STORAGE/labcompose/work/c8/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp final1x1 $VALIDATION_STORAGE/labcompose/work/c1/build_ExtraTimingOpt/gateware/alinx_ax7101_route.dcp] {
  open_checkpoint $dcp
  report_utilization -file $VALIDATION_STORAGE/labcompose/work/routed-eto/${tag}_utilization_route.rpt
  foreach temp {0 85} {
    set_operating_conditions -junction_temp $temp
    foreach corner {Slow Fast} {
      config_timing_corners -corner $corner -delay_type min_max
      foreach other {Slow Fast} { if {$other ne $corner} { config_timing_corners -corner $other -delay_type none } }
      report_timing -delay_type min -max_paths 1 -significant_digits 4 -file $VALIDATION_STORAGE/labcompose/work/routed-eto/${tag}_${corner}_${temp}C_hold4.rpt
      report_timing -delay_type max -max_paths 1 -significant_digits 4 -file $VALIDATION_STORAGE/labcompose/work/routed-eto/${tag}_${corner}_${temp}C_setup4.rpt
    }
  }
  close_design
}
