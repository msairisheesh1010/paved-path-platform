# PodCrashLooping

**Fires when** a container restarts more than 3 times in 10 minutes.

**Automatic response:** one restart of the workload per 10 minutes (cooldown),
within the hourly action budget. A restart only helps with transient state, so a
second alert within the cooldown escalates instead.

**If you are paged:** check the RCA category first. `out_of_memory` → raise the
memory limit in `services/<svc>/values.yaml`; `config_error` → missing secret or
config; `image_pull` → bad tag or registry access.
