{
  description = "zonkey development environment";

  # Optional: plain `uv` works too (see the README). With Nix and direnv,
  # entering this folder provides the tools below, and leaving it removes them.
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-26.11";

  outputs = { nixpkgs, ... }:
    let
      systems = [ "aarch64-darwin" "x86_64-darwin" "aarch64-linux" "x86_64-linux" ];
      forAllSystems = f:
        nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (pkgs:
        let python = pkgs.python313; # the newest version CI tests
        in {
          default = pkgs.mkShell {
            packages = [
              python
              pkgs.uv
              pkgs.nixpkgs-fmt # for this file
            ];

            # Build .venv on Nix's Python rather than one uv downloads, so the
            # whole toolchain comes from flake.lock. uv still installs the
            # Python packages from uv.lock.
            env = {
              UV_PYTHON = "${python}/bin/python3";
              UV_PYTHON_DOWNLOADS = "never";
            };

            shellHook = ''
              uv sync --quiet
              export PATH="$PWD/.venv/bin:$PATH"
            '';
          };
        });
    };
}
