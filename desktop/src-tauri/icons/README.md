# App icons

Generated from `desktop/assets/icons/icon.png` (1024x1024) with
`npm run tauri -- icon assets/icons/icon.png`, run in `desktop/`, and committed.
The bundle uses the five files listed under `bundle.icon` in `tauri.conf.json`;
`icon.png` is kept as the full-size output. The command also writes Android,
iOS and Windows Store sets (`android/`, `ios/`, `Square*Logo.png`,
`StoreLogo.png`, `64x64.png`): delete them, no target here uses them.
