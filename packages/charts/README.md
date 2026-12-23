# charts

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Library-agnostic bar charts. Describe a chart once; draw it with any library through an adapter.

| Piece | What it is |
|---|---|
| `BarChart`, `Bar` | The chart: title, bars, labels, colours, an optional footnote (a data credit, say). No library in sight |
| `ColorScale` | A colour per value, along a gradient, in plain Python |
| `ChartRenderer` | The port: `render(chart, image_format) -> bytes` |
| `MatplotlibRenderer` | The adapter included. Switching library = writing another adapter. Matplotlib is not thread-safe, so it draws one chart at a time per process, from any thread; bars sharing a label stay separate bars |
| `ImageFormat` | `png` (an image) or `svg` (a scalable plot) |

```python
from charts import Bar, BarChart, ColorScale, ImageFormat, MatplotlibRenderer

scale = ColorScale(-10, 35, ["#5aa9ff", "#a8e6b5", "#ff7a59"])
chart = BarChart("Temperature", (Bar("Tokyo", 15.0, scale.color_for(15.0)),))
png = MatplotlibRenderer().render(chart, ImageFormat.PNG)
```
