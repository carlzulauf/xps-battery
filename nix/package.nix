{ lib
, python3Packages
, wrapGAppsHook4
, gobject-introspection
, gtk4
, libadwaita
, adwaita-icon-theme
, dbus
}:

python3Packages.buildPythonApplication {
  pname = "xps-battery-gui";
  version = lib.strings.trim (builtins.readFile ../VERSION);
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../pyproject.toml
      ../VERSION
      ../LICENSE
      ../src
      ../tests
      ../data
    ];
  };

  build-system = [ python3Packages.setuptools ];

  nativeBuildInputs = [
    wrapGAppsHook4
    gobject-introspection
  ];

  buildInputs = [
    gtk4
    libadwaita
    adwaita-icon-theme
  ];

  dependencies = with python3Packages; [
    pygobject3
    pycairo
  ];

  nativeCheckInputs = [
    python3Packages.pytestCheckHook
    gtk4 # gtk4-broadwayd, so the widget tests get a display in the sandbox
    dbus # dbus-daemon, for the tray's D-Bus test
  ];

  # Python wraps the script itself; hand it the GApps environment instead of
  # wrapping twice.
  dontWrapGApps = true;
  preFixup = ''
    makeWrapperArgs+=("''${gappsWrapperArgs[@]}")
  '';

  postInstall = ''
    install -Dm644 data/io.github.carlzulauf.XpsBattery.desktop \
      $out/share/applications/io.github.carlzulauf.XpsBattery.desktop
    cp -r data/icons $out/share/icons
    install -Dm644 -t $out/share/xps-battery/tray data/tray/*.svg
  '';

  # The widget tests need a display: run them against a private, headless
  # Broadway server (no browser is ever attached).
  preCheck = ''
    export HOME=$(mktemp -d)
    export XDG_RUNTIME_DIR=$(mktemp -d)
    gtk4-broadwayd :7 &
    broadwayd_pid=$!
    export GDK_BACKEND=broadway BROADWAY_DISPLAY=:7
  '';
  postCheck = ''
    kill $broadwayd_pid || true
  '';

  pythonImportsCheck = [ "xps_battery" ];

  meta = {
    description = "GTK4/libadwaita app for the Dell XPS battery charge mode and history";
    homepage = "https://github.com/carlzulauf/xps-battery";
    license = lib.licenses.gpl3Plus;
    mainProgram = "xps-battery-gui";
    platforms = lib.platforms.linux;
  };
}
