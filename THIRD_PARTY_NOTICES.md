# Third-party notices

The code in this repository is licensed as described in `LICENSE` and `NOTICE`.
The release archives built by `.github/workflows/release-*.yml` additionally
bundle the third-party software listed below. The Windows components are
downloaded by the workflows from the pinned URL and verified against the pinned
SHA-256 **before** extraction or execution; the workflows fail closed on any
mismatch. The browser libraries are kept unchanged in this repository under
`tools/vendor/`, each file with the SHA-256 recorded here (checked by
`tests/test_vendor.py`).

## Bundled in every archive (all platforms)

The browser libraries the editor screens load. They travel in every archive as
`program/vendor/` and the hub serves them to the browser from this computer at
`/vendor/...`; nothing is fetched from another site at run time.

### three.js 0.160.0, bundled as `program/vendor/three-0.160.0/`

- Source: <https://registry.npmjs.org/three/-/three-0.160.0.tgz>
  (npm registry integrity `sha512-DLU8lc0zNIPkM7rH5/e1Ks1Z8tWCGRq6g8mPowdDJpw1CFBJMU7UoJjC6PefXW7z//SSl0b2+GCw14LB+uDhng==`)
- Files taken unchanged from the package, with their SHA-256:
  - `tools/vendor/three-0.160.0/build/three.module.min.js` `3e690ac7d180b0aadf0891bea39eec643e29e2d3e75c99b18689518665f69ba6`
  - `tools/vendor/three-0.160.0/examples/jsm/controls/OrbitControls.js` `5a44a9e86a2a0fb11933eed69bc2cd33c76a496854c1aed6ed776efa87d7b064`
  - `tools/vendor/three-0.160.0/LICENSE` `852e0e8699169bf9f6fdc6bda3e682d078dcbc738b5d33e74df594721bff271d`
- Copyright: © 2010-2023 three.js authors
- License: MIT. The full text is included in the archive as
  `program/vendor/three-0.160.0/LICENSE`.

### Leaflet 1.9.4, bundled as `program/vendor/leaflet-1.9.4/`

- Source: <https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz>
  (npm registry integrity `sha512-nxS1ynzJOmOlHp+iL3FyWqK89GtNL8U8rvlMOsQdTTssxZwCXh8N2NB3GDQOL+YR3XnWyZAxwQixURb+FA74PA==`)
- Files taken unchanged from the package, with their SHA-256:
  - `tools/vendor/leaflet-1.9.4/dist/leaflet.js` `db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a`
  - `tools/vendor/leaflet-1.9.4/dist/leaflet.css` `a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6`
  - `tools/vendor/leaflet-1.9.4/dist/images/layers.png` `1dbbe9d028e292f36fcba8f8b3a28d5e8932754fc2215b9ac69e4cdecf5107c6`
  - `tools/vendor/leaflet-1.9.4/dist/images/layers-2x.png` `066daca850d8ffbef007af00b06eac0015728dee279c51f3cb6c716df7c42edf`
  - `tools/vendor/leaflet-1.9.4/dist/images/marker-icon.png` `574c3a5cca85f4114085b6841596d62f00d7c892c7b03f28cbfa301deb1dc437`
  - `tools/vendor/leaflet-1.9.4/dist/images/marker-icon-2x.png` `00179c4c1ee830d3a108412ae0d294f55776cfeb085c60129a39aa6fc4ae2528`
  - `tools/vendor/leaflet-1.9.4/dist/images/marker-shadow.png` `264f5c640339f042dd729062cfc04c17f8ea0f29882b538e3848ed8f10edb4da`
  - `tools/vendor/leaflet-1.9.4/LICENSE` `53e8dc25862014e4324741ca18fbe3611e11d42ef69f59f86ea8c5389647d4cb`
- Copyright: © 2010-2023, Volodymyr Agafonkin; © 2010-2011, CloudMade
- License: BSD 2-Clause License (BSD-2-Clause). The full text is included in the
  archive as `program/vendor/leaflet-1.9.4/LICENSE`.

## Bundled in the Windows archives

### Python (embeddable package), bundled as `PythonPortable/`

- Version: 3.14.7 (`python-3.14.7-embed-amd64.zip`)
- Source: <https://www.python.org/ftp/python/3.14.7/python-3.14.7-embed-amd64.zip>
- SHA-256: `d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15`
- Copyright: © 2001 Python Software Foundation; © 1995-2001 Corporation for
  National Research Initiatives; © 1991-1995 Stichting Mathematisch Centrum
- License: Python Software Foundation License Version 2 (PSF-2.0).
  The full text is included in the archive as `PythonPortable/LICENSE.txt`.

### MinGit (Git for Windows), bundled as `PortableGit/`

- Version: 2.55.0.5 (`MinGit-2.55.0.5-64-bit.zip`, tag `v2.55.0.windows.5`)
- Source: <https://github.com/git-for-windows/git/releases/download/v2.55.0.windows.5/MinGit-2.55.0.5-64-bit.zip>
- SHA-256: `56d7b226b7693196cfc71fef26568f536c4a021ab6c37ff2db4287bed908e96e`
- Copyright: © Junio C Hamano and the Git project contributors;
  © the Git for Windows project contributors
- License: GNU General Public License version 2.0 (GPL-2.0-only).
  The full text is included in the archive as `PortableGit/LICENSE.txt`;
  licenses of components shipped inside MinGit are under
  `PortableGit/mingw64/share/licenses/`.
- Corresponding source: <https://github.com/git-for-windows/git>
  (tag `v2.55.0.windows.5`). The binaries are redistributed unmodified from
  the official Git for Windows release.

## macOS archives

The macOS archives bundle no third-party binaries (they run on the
system-provided `python3` and `git`). Besides the browser libraries above, only
this repository's own files, `LICENSE`, `NOTICE`, and this document are included.

## Updating the pinned versions

When bumping a bundled component, update the URL and SHA-256 both here and in
the workflow `env:` blocks, and record the verification (download + local
`shasum -a 256`, plus the upstream-published checksum when available) in the
pull request.

When bumping a browser library, take its files from the package's npm registry
tarball after checking the tarball against the registry's `dist.integrity`,
put them unchanged in a new `tools/vendor/<name>-<version>/` folder in place
of the old one, point the pages at the new folder, and update the version,
source, integrity and file list with their SHA-256 here.
