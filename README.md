# Grafton Farmhouse — Walkthrough

A first-person, walk-around version of the Grafton Farmhouse map from
Phasmophobia, built from the actual game assets on disk. No game required,
works fully offline.

## How to open it

**Windows (easiest):** double-click `Installers to give/GraftonFarmhouse.exe`
— it installs itself to `%LOCALAPPDATA%\Programs`, puts a shortcut on the
desktop, and opens the walkthrough in its own window. Single file, nothing
to install manually.

**Android:** sideload `Installers to give/GraftonFarmhouse.apk`
(tap it on the phone, allow "install unknown apps"). Touch controls:
left stick to move, drag to look, RUN / JUMP / LIGHT buttons.

**In a browser instead:** double-click `Play Grafton.bat`
(it starts a tiny local web server and opens the page in your browser).

**Or manually:** open a terminal in this folder and run

```
python -m http.server 8642
```

then visit http://localhost:8642

Any static file server works (`npx serve`, VS Code Live Server, etc.) —
a server is needed because browsers block some features on `file://`.

## Controls

| Key | Action |
|-----|--------|
| Click | capture mouse / start walking |
| WASD | move |
| Shift | run |
| Space | jump |
| F | flashlight |
| L | day / night lighting |
| Esc | release mouse |

## What's in here

- `GraftonFarmhouse.exe` — standalone app (built with PyInstaller + pywebview)
- `launcher.py` + `GraftonFarmhouse.spec` — how the exe is built
- `index.html` — the viewer (Three.js, all local, no CDN)
- `grafton.glb` — the extracted map (~250 MB, meshopt-compressed, real game meshes + textures)
- `vendor/` — Three.js and collision libraries, fully local
- `work/` — the Python extraction pipeline (for the curious)

## Notes

- Built for personal use — the assets belong to Kinetic Games.
- Missing vs. the real game: ghosts, evidence, lighting bake/lightmaps,
  ambient audio, and anything that was a particle/skinned effect.
- Collision is approximate (walls/floors/props only — no furniture you
  can stand on that isn't real geometry).
