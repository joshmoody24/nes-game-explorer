{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { nixpkgs, ... }:
    let
      pkgs = nixpkgs.legacyPackages.x86_64-linux;
      shim = pkgs.stdenv.mkDerivation {
        name = "libretro-shim";
        src = ./shim;
        buildPhase = "$CC -O2 -shared -fPIC shim.c -o libshim.so";
        installPhase = "mkdir -p $out/lib && cp libshim.so $out/lib/";
      };
      # QuickNES that skips the passes of a loop waiting for an interrupt, stays exact when silent, and plays a ROM's translated code
      # (tests/test_core.py). Its headers go along: that code is compiled against them (translated/).
      quicknes = pkgs.libretro.quicknes.overrideAttrs {
        patches = [ ./shim/quicknes.patch ./shim/pieces.patch ];
        postInstall = "find nes_emu libretro -name '*.h' | cpio -pdm $out/include";
        nativeBuildInputs = pkgs.libretro.quicknes.nativeBuildInputs ++ [ pkgs.cpio ];
      };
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
        QUICKNES_HEADERS = "${quicknes}/include";
        STOCK_QUICKNES_CORE = coreIn pkgs.libretro.quicknes;
        SHIM = "${shim}/lib/libshim.so";
      };
    };
}
