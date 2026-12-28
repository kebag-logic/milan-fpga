# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""aecp_identify_mutants.py - the AECP campaign's planted defects in the local IDENTIFY (IEEE 1722.1-2021 7.3.4, 7.2.22;
Milan v1.2 5.3.12, 5.4.5.2): the toggle's wait for a ready core, its expiry at the advertised reset_time, the
rounding of that time to the core's clock and the platform timer it asks for. aecp_mutants.py plants each row; every
named check must fail on its own words."""

TOGGLE = 'Core.ALocalIdentifyToggleNotifiesEveryRegisteredController'
EXPIRY = 'Core.TheIdentifyExpiresAtItsAdvertisedResetTime'
NOTICE = 'Core.APressThatSetsIdentifySendsIdentifyNotifications'
#: built without CTRL_IDENTIFY_BUTTON, as the FPGA images are; aecp_mutants.py plants its rows in that build
NO_BUTTON = 'Core.WithoutAButtonAToggleSendsNoIdentifyNotifications'

ROWS = (
    ('identify-toggle-ignores-a-busy-core', 'aecp.c',
     '\tif (!aecp_ready(a) || a->waiting || a->start_pending || a->unlocked || !applied(a)) {',
     '\tif (a->waiting || a->start_pending || a->unlocked || !applied(a)) {',
     (TOGGLE, 'one local change at a time while its notices wait for the egress')),
    ('identify-local-wait-unbounded', 'aecp.c',
     '\t\t\tif (!due(a->now, a->wait_deadline)) {', '\t\t\tif (true) {',
     ('Core.ALocalIdentifyChangeThatNeverAppliesReleasesTheCore', 'a face timeout releases the local notice slot')),
    ('identify-local-wait-skipped', 'aecp.c',
     '\tif (a->local_identify) {\n\t\tif (!applied(a)) {',
     '\tif (a->local_identify) {\n\t\tif (false) {',
     ('Core.ALocalIdentifyChangeThatNeverAppliesReleasesTheCore', 'no local notice before the face commits')),
    ('identify-never-expires', 'aecp.c',
     '\tif (a->identify_timer.armed && due(a->now, a->identify_timer.deadline)) {',
     '\tif (false && a->identify_timer.armed && due(a->now, a->identify_timer.deadline)) {',
     (EXPIRY, 'the IDENTIFY clears at its reset_time')),
    ('identify-reset-time-rounded-down', 'aecp.c',
     'a->identify_timer.deadline = a->now + us / 1000u + (us % 1000u != 0u);',
     'a->identify_timer.deadline = a->now + us / 1000u;',
     (EXPIRY, '1500 us rounds up to 2 ms')),
    ('identify-expiry-not-on-the-timer', 'aecp.c',
     '\tif (!a->local_identify && a->identify_timer.armed && (!armed || due(deadline, a->identify_timer.deadline))) {',
     '\tif (false && !a->local_identify && a->identify_timer.armed && '
     '(!armed || due(deadline, a->identify_timer.deadline))) {',
     (EXPIRY, "the platform's timer is asked for the IDENTIFY's expiry")),
    # the identification notification (IEEE 1722.1-2021 7.5.1; Milan v1.2 5.4.5.4)
    ('identify-notice-never-sent', 'aecp.c', '\tif (identify_notice(a)) {', '\tif (false && identify_notice(a)) {',
     (NOTICE, 'the press sends a first copy on every interface, identifySequenceID 0')),
    ('identify-notice-one-copy', 'aecp.c', '(a->identify_notice.copy + 1u) % AECP_IDENTIFY_COPIES)',
     '(a->identify_notice.copy + 1u) % 1u)',
     (NOTICE, 'three copies 150 ms apart share identifySequenceID')),
    ('identify-notice-sequence-per-copy', 'aecp.c',
     '\tif (a->identify_notice.owed == 0u && a->identify_notice.copy == 0u) {',
     '\tif (a->identify_notice.owed == 0u) {',
     (NOTICE, 'three copies 150 ms apart share identifySequenceID')),
    ('identify-notice-outlives-identify', 'aecp.c', '\t\ta->identify_notice.pressed = false;\n', '',
     (NOTICE, 'a controller clearing IDENTIFY ends them')),
    ('identify-notice-not-on-the-timer', 'aecp.c',
     '\tif (!a->local_identify && (a->identify_notice.pressed || a->identify_notice.copy != 0u) &&\n\t    (!armed',
     '\tif (false && !a->local_identify && (a->identify_notice.pressed || '
     'a->identify_notice.copy != 0u) &&\n\t    (!armed',
     (NOTICE, "the platform's timer is asked for the next copy")),
    ('identify-notice-any-controller', 'aecp.c',
     'AECP_IDENTIFY_CONTROLLER, a->identify_notice.sequence,', '0u, a->identify_notice.sequence,',
     (NOTICE, 'the controller_entity_id of Table 7-180')),
    # without an identify button the toggle is still the local IDENTIFY's toggle
    ('identify-toggle-never-clears', 'aecp.c',
     'aecp_identify_set(a, d, index, a->identify == 0u ? 255u : 0u);', 'aecp_identify_set(a, d, index, 255u);',
     (NO_BUTTON, 'the toggle clears IDENTIFY')),
)
