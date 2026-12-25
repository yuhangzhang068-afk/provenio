# 自托管字体与许可证（2026-12-18）

| 字体 | 来源 | 版本 | 许可证 | 文件 |
|---|---|---|---|---|
| IBM Plex Mono Regular / SemiBold | github.com/google/fonts `ofl/ibmplexmono` | 静态 TTF | SIL OFL 1.1 | `files/IBMPlexMono-*.ttf` |
| Noto Sans SC Variable | npm `@fontsource-variable/noto-sans-sc` | 5.3.2 | SIL OFL 1.1 | `files/noto-sans-sc-*-wght-normal.woff2` + `noto-sans-sc.css` |
| Noto Serif SC Variable | npm `@fontsource-variable/noto-serif-sc` | 5.3.2 | SIL OFL 1.1 | `files/noto-serif-sc-*-wght-normal.woff2` + `noto-serif-sc.css` |

许可证全文：`LICENSE-IBMPlexMono-OFL.txt`、`LICENSE-NotoSansSC-OFL.txt`、`LICENSE-NotoSerifSC-OFL.txt`。
Vite `publicDir` 指向本目录，构建时随静态资源自托管，无外部字体 CDN 请求。
