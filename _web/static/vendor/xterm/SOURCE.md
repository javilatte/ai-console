# xterm.js

The terminal emulator of the consoles, copied unmodified from the npm packages (MIT license, see LICENSE in this folder):

- `@xterm/xterm` 6.0.0: `lib/xterm.js`, `css/xterm.css`. Package integrity `sha512-TQwDdQGtwwDt+2cgKDLn0IRaSxYu1tSUjgKarSDkUM0ZNiSRXFpjxEsvc/Zgc5kq5omJ+V0a8/kIM2WD3sMOYg==`
- `@xterm/addon-fit` 0.11.0: `lib/addon-fit.js`. Package integrity `sha512-jYcgT6xtVYhnhgxh3QgYDnnNMYTcf8ElbxxFzX0IZo+vabQqSPAjC3c1wJrKB5E19VwQei89QCiZZP86DCPF7g==`
- `@xterm/addon-unicode11` 0.9.0: `lib/addon-unicode11.js`. Package integrity `sha512-FxDnYcyuXhNl+XSqGZL/t0U9eiNb/q3EWT5rYkQT/zuig8Gz/VagnQANKHdDWFM2lTMk9ly0EFQxxxtZUoRetw==` (checked against the registry's value). It makes xterm measure wide characters (emoji, ⛔ ✅) like tmux and Claude do; with the default Unicode 6 widths the cursor drifts and old text is left on screen.

Pinned by hash in `skills.lock` (entry `_web/static/vendor`). It is served from here, never from a CDN.
