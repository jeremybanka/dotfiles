# Clean and dirty execution

Run Git, gh, Codex, Claude and scrubs in clean space. Install project tools
with mise and invoke them through the guest proxies or scrubs-dirty-exec.
Dirty commands get the current project and a synthetic home. Managed tasks
get private dirty temporary storage and runtime profiles.

Do not expose credentials, other checkouts or ambient Nix binaries to a
dependency. Add a runtime dependency through mise or request a narrowly
reviewed helper. Keep project package stores isolated.
