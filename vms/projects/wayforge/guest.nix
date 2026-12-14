{ lib, pkgs, scrubsGuestUser ? null, ... }:
let
  primaryUser = scrubsGuestUser;
in
{
  imports = [
    ../../modules/clean-postgres.nix
    ../../modules/dirty-postgres-build.nix
    ./wayfarer-ci.nix
  ];

  # Observe collection decisions before enabling disposal on Wayforge.
  scrubs.workspaces.reportOnly = true;

  environment.systemPackages = with pkgs; [
    python3
    (writeShellScriptBin "python" ''
      exec ${python3}/bin/python3 "$@"
    '')
  ];

  # Wayforge currently expects an ambient local Postgres during development.
  # Keep this relaxed setup scoped to the project shim rather than the base VM.
  services.postgresql.authentication = lib.mkForce ''
    local all all trust
    host all all 127.0.0.1/32 trust
    host all all ::1/128 trust
  '';
}
