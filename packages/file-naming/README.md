# file-naming

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

One naming rule for every file the project generates, so any file says what made it and when:

```
<function>_<YYYY-MM-DD>_<HH-MM-SS>_<action>_<id>.<extension>
weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png
```

| Part | Meaning |
|---|---|
| function | What produced the file: `weather-csv`, `weather-chart` |
| date, time | When, in UTC; `-` in the time because Windows forbids `:` |
| action | What the file holds: `temperature-ranked-desc` |
| id | 6 random characters: files made in the same second practically never collide (2 billion combinations) |

```python
from file_naming import generate_file_name

generate_file_name("weather-csv", "temperature-ranked-desc", "csv")
```
