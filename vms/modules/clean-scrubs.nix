{ config, lib, pkgs, scrubsGuestUser, ... }:
let
  cfg = config.scrubs.workspaces;
  instructions = builtins.readFile ../policies/AGENTS.md;
  cli = pkgs.writeShellScriptBin "scrubs" ''
    exec ${pkgs.python3}/bin/python3 -I ${../workspaces/scrubs.py} "$@"
  '';
  hook = event: [{
    hooks = [{
      type = "command";
      command = "${cli}/bin/scrubs work ${event}";
    }];
  }];
in {
  options.scrubs.workspaces = {
    enable = lib.mkEnableOption "Scrubs developer task workspaces";
    reportOnly = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Preserve managed tasks on sweeps, finish and Claude removal, and warn on unmanaged admission.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ cli pkgs.util-linux ];
    environment.etc = {
      "scrubs/policies".source = ../policies;
      "scrubs/workspaces.json".text = builtins.toJSON {
        user = scrubsGuestUser;
        inherit (cfg) reportOnly;
      };
      "codex/config.toml".text = "developer_instructions = ${builtins.toJSON instructions}\n";
      "claude-code/CLAUDE.md".text = instructions;
      "claude-code/managed-settings.json".text = builtins.toJSON {
        hooks = {
          WorktreeCreate = hook "claude-create";
          WorktreeRemove = hook "claude-remove";
        };
      };
    };
    systemd.services.scrubs-workspaces = {
      description = "Collect expired Scrubs tasks";
      serviceConfig = {
        Type = "oneshot";
        User = scrubsGuestUser;
        UMask = "0077";
        ExecStart = "${cli}/bin/scrubs work sweep";
        NoNewPrivileges = true;
        TimeoutStartSec = "10min";
      };
    };
    systemd.timers.scrubs-workspaces = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnCalendar = "*-*-* *:00/15:00";
        Persistent = true;
      };
    };
  };
}
