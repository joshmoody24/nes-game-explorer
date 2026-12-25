{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { nixpkgs, ... }:
    let
      pkgs = nixpkgs.legacyPackages.x86_64-linux;
      shim = pkgs.stdenv.mkDerivation {
        name = "libretro-shim";
        src = ./shim;
        buildPhase = "$CC -O2 -shared -fPIC shim.c -o libshim.so; $CC -O2 -shared -fPIC pocket.c -o pocket_libretro.so";
        installPhase = "mkdir -p $out/lib && cp *.so $out/lib/";
      };
      # What a step changed (news.py). One file and no packages: plain rustc.
      news = pkgs.runCommandCC "news" { nativeBuildInputs = [ pkgs.rustc ]; } ''
        mkdir -p $out/lib && rustc --edition 2021 -D warnings -C opt-level=3 -C panic=abort --crate-type cdylib ${./news.rs} -o $out/lib/libnews.so
      '';
      # QuickNES that skips the passes of a loop waiting for an interrupt, and stays exact when silent (tests/test_core.py).
      quicknes = pkgs.libretro.quicknes.overrideAttrs { patches = [ ./shim/quicknes.patch ]; };
      coreIn = package: "${package}/lib/retroarch/cores/quicknes_libretro.so";
    in
    {
      devShells.x86_64-linux.default = pkgs.mkShell {
        packages = [
          (pkgs.python313.withPackages (ps: [ ps.numpy ps.scipy ps.scikit-learn ps.zstandard ps.pytest ps.pytest-xdist ]))
          pkgs.ffmpeg-headless
          pkgs.cc65  # builds tiny/, our own test game
        ];
        QUICKNES_CORE = coreIn quicknes;
        STOCK_QUICKNES_CORE = coreIn pkgs.libretro.quicknes;
        SHIM = "${shim}/lib/libshim.so";
        NEWS = "${news}/lib/libnews.so";
        POCKET_CORE = "${shim}/lib/pocket_libretro.so";  # our made-up console (console.py)
      };
    };
}
