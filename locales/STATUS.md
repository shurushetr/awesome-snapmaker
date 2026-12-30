# Translation Status

Translations are maintained directly in this repository via GitHub Pull Requests.
Baseline (`locales/en.yml`): **180 keys**.

## Locale Coverage

| Locale | File | Key Parity | Translated (Non-EN) | Missing | Extra |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `ar` | [`ar.yml`](./ar.yml) | 180/180 (100.0%) | 179/180 | 0 | 0 |
| `da` | [`da.yml`](./da.yml) | 180/180 (100.0%) | 173/180 | 0 | 0 |
| `de` | [`de.yml`](./de.yml) | 180/180 (100.0%) | 172/180 | 0 | 0 |
| `en-pirate` | [`en-pirate.yml`](./en-pirate.yml) | 180/180 (100.0%) | 171/180 | 0 | 0 |
| `es` | [`es.yml`](./es.yml) | 180/180 (100.0%) | 174/180 | 0 | 0 |
| `fr` | [`fr.yml`](./fr.yml) | 180/180 (100.0%) | 173/180 | 0 | 0 |
| `he` | [`he.yml`](./he.yml) | 180/180 (100.0%) | 179/180 | 0 | 0 |
| `it` | [`it.yml`](./it.yml) | 180/180 (100.0%) | 172/180 | 0 | 0 |
| `pl` | [`pl.yml`](./pl.yml) | 180/180 (100.0%) | 176/180 | 0 | 0 |
| `ru` | [`ru.yml`](./ru.yml) | 180/180 (100.0%) | 178/180 | 0 | 0 |
| `zh-cn` | [`zh-cn.yml`](./zh-cn.yml) | 180/180 (100.0%) | 179/180 | 0 | 0 |
| `zh-hk` | [`zh-hk.yml`](./zh-hk.yml) | 180/180 (100.0%) | 179/180 | 0 | 0 |

## Missing / Extra Key Checklist

All target locales have 100% key parity with `locales/en.yml`.

## How to Contribute a Translation

1. Edit an existing `locales/<lang>.yml` file (or copy `locales/en.yml` for a new language).
2. Keep YAML keys identical to `locales/en.yml` and preserve placeholders such as `{link}`.
3. Open a Pull Request on GitHub — CI validates YAML syntax, key parity, and safety automatically.
