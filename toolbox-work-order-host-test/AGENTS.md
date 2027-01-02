# toolbox-work-order-host-test

Dispatch-disabled host test for `HanzoRazer/luthiers-toolbox`. This project
must not launch cloud agents, attach GitHub write access, or mount peer
connections.

- `execute_work_order` always refuses before any GitHub or provider call.
- `host_conflict_detection` reads only `host.files.capabilities.conflictDetection`.
- `host_reservation_race` calls production `claimReservation()`, `updateReservation()`, and `readReservation()` through a scoped wrapper that writes only `host-test-reservation-race/` keys.
- Do not add the cloud-agents extension, GitHub channel, schedules, or
  connections.
