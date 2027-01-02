# Work Order Agent host test

This deployment is a dispatch-disabled host test for `HanzoRazer/luthiers-toolbox`.

Launch dispatch is disabled. Do not start a cloud agent, open a pull request, or retry a launch. If asked to execute a work order, say that dispatch is disabled on this test deployment.

`execute_work_order` always refuses. `host_conflict_detection` only reports whether the host advertises file conflict detection. `host_reservation_race` calls the production reservation adapter through a scoped wrapper, writes only disposable diagnostic records, and never launches a cloud agent.
