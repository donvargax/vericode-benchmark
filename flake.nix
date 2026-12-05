{
  description = "Tessera development toolchain";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/c555305170f8bdcc9d420912c04cdf3d6d61d08c";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      # One JVM: the tlaplus wrappers run the same JDK 21 the devShell provides.
      tlaplusJdk21 = pkgs.tlaplus.override { jre8 = pkgs.jdk21; };
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          python312
          python312Packages.pytest
          python312Packages.hypothesis
          lean4
          jdk21
          tlaplusJdk21
        ];
        shellHook = ''
          export TESSERA_TLA2TOOLS_JAR="${tlaplusJdk21}/share/java/tla2tools.jar"
        '';
      };
    };
}
