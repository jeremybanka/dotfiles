# Storage

The guest checks managed tasks every 15 minutes and before creation.
Normal expiry is 24 idle hours. Below 20 GiB free inspect the largest
consumers. Below 10 GiB free even handoffs can expire after two idle hours.
The collector works oldest first toward 20 GiB and refuses new tasks if
less than 10 GiB remains. Live work and uncommitted changes are protected.
Pressure never shortens branch retention or authorizes discarding unique work.

Keep downloads, experimental Nix result links and builds inside the task.
Never use Git locks, hidden copies or backup branches to extend retention.
The timer leaves primaries, unrelated Git registrations, global stores,
system generations, chat history, credentials and CI data alone.
