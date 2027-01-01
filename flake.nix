{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { nixpkgs, ... }:
    let
      pkgs = nixpkgs.legacyPackages.x86_64-linux;
      # QuickNES that skips the passes of a loop waiting for an interrupt, stays exact when silent, and plays a ROM's translated code
      # (core/src/translate.rs). Its headers go along: that code is compiled against them.
      quicknes = pkgs.libretro.quicknes.overrideAttrs {
        patches = [ ./shim/quicknes.patch ./shim/pieces.patch ];
        postInstall = "find nes_emu libretro -name '*.h' | cpio -pdm $out/include";
        nativeBuildInputs = pkgs.libretro.quicknes.nativeBuildInputs ++ [ pkgs.cpio ];
      };
      env = {
        QUICKNES_CORE = "${quicknes}/lib/retroarch/cores/quicknes_libretro.so";
        QUICKNES_HEADERS = "${quicknes}/include";
        TINY_ROM = tiny "";
        TINY_SLOW_DEATH_ROM = tiny "-DDYING_FRAMES=3000";
        TINY_HUNGRY_ROM = tiny "-DHUNGRY=1";
        TINY_FORGETS_ROM = tiny "-DFORGETS=1";
        TINY_THROUGH_ROM = tiny "-DTHROUGH=1";
        TINY_TWO_DOORS_ROM = tiny "-DTHROUGH=1 -DDOORS=2 -DDOOR_SHOTS=20 -DBOX_AMMO=0 -DHAZARD=0";
      };
      tiny = knobs: pkgs.runCommand "tiny.nes" { nativeBuildInputs = [ pkgs.cc65 ]; } "sh ${./tiny}/build $out ${knobs}";
      explorer = pkgs.rustPlatform.buildRustPackage ({
        name = "explorer";
        src = with pkgs.lib.fileset; toSource { root = ./.; fileset = unions [ ./core ./names ./tiny/winning_line.txt ./tiny/hungry_line.txt ]; };
        cargoRoot = "core";
        buildAndTestSubdir = "core";
        cargoLock.lockFile = ./core/Cargo.lock;
        nativeBuildInputs = [ pkgs.makeWrapper pkgs.pkg-config ];
        buildInputs = [ pkgs.zstd ];
        checkType = "debug"; # a release build stops dead on a panic, and tests need to catch it
        preCheck = "export NIX_ENFORCE_PURITY=0"; # a test links translated code outside the build's folder
        # What it runs besides itself: a compiler for a game's translated code, ffmpeg for clips.
        postInstall = "wrapProgram $out/bin/explorer --set-default QUICKNES_CORE $QUICKNES_CORE --set-default QUICKNES_HEADERS $QUICKNES_HEADERS --suffix PATH : ${pkgs.lib.makeBinPath [ pkgs.gcc pkgs.ffmpeg-headless ]}";
      } // env);
    in
    {
      packages.x86_64-linux = { default = explorer; tiny = tiny ""; };
      devShells.x86_64-linux.default = pkgs.mkShell ({
        packages = [ pkgs.cargo pkgs.rustc pkgs.clippy pkgs.rustfmt pkgs.cargo-mutants pkgs.pkg-config pkgs.zstd pkgs.cc65 pkgs.ffmpeg-headless pkgs.jq ];
      } // env);
    };
}
