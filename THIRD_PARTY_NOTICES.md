# Third-Party Notices

CroonQueue is released under the MIT License (see [`LICENSE`](LICENSE)). It uses the following third-party software and assets.

## Frontend (build-time / dev)

| Package | License |
| --- | --- |
| Svelte | MIT |
| SvelteKit (`@sveltejs/kit`) | MIT |
| `@sveltejs/adapter-static` | MIT |
| `@sveltejs/vite-plugin-svelte` | MIT |
| Vite | MIT |
| `svelte-check` | MIT |
| TypeScript | Apache-2.0 |

## Backend (runtime)

| Package | License |
| --- | --- |
| FastAPI | MIT |
| Pydantic | MIT |
| Uvicorn | BSD-3-Clause |
| HTTPX | BSD-3-Clause |
| python-qrcode (`qrcode`) | BSD-3-Clause |
| yt-dlp | Unlicense |
| `edge-tts` | LGPL-3.0-only AND MIT |

## Backend (test)

| Package | License |
| --- | --- |
| pytest | MIT |

## Fonts

**Plus Jakarta Sans** is self-hosted as a variable WOFF2 in `web/static/fonts/` and is licensed under the **SIL Open Font License, Version 1.1**. The full license text is included at [`web/static/fonts/OFL-PlusJakartaSans.txt`](web/static/fonts/OFL-PlusJakartaSans.txt).

## External services

CroonQueue integrates with third-party services at runtime; their own terms and privacy policies apply:

- **YouTube IFrame Player API** — fallback playback and terms of service.
- **Public Invidious and Piped instances** — optional stream resolution; CroonQueue may query instance APIs server-side for metadata (`PUBLIC_RELAY`) and the TV browser loads media directly from googlevideo or, when direct URLs are rejected, through a public Invidious instance’s proxy. Instances are operated by third parties and receive requested video IDs.
- **YouTube / InnerTube search** — server-side search (Karaoke / Lyrics / Official MV modes) via YouTube's web endpoints.

CroonQueue servers do not proxy or store third-party media streams; playback URLs load directly in the TV browser from googlevideo or a public Invidious proxy.

## Notes

- Full license text for each package is distributed with the package in `node_modules/` or the Python environment and in the upstream repositories.
- Branding assets (`static/` source files and `web/static/` runtime copies), app icons, score sounds, and requester microphone artwork in this repository are first-party CroonQueue assets.
