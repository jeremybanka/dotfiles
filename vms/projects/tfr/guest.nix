{ ... }:
{
  imports = [
    ../../modules/clean-docker.nix
    ../../modules/dirty-gcloud-build.nix
    ../../modules/dirty-postgres-build.nix
  ];

  scrubs.workspaces.reportOnly = true;
}
