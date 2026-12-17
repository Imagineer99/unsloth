# Unsloth PR #24174 · Image URL detection

[Reproduction bundle](Unsloth-24174-reproduction.zip) · [Recorded results](observations.txt)

| Local A/B check | Before | After |
| --- | --- | --- |
| `asset` with `/chart.PNG#view` | Image missed | Image detected |
| `asset` with `/post?next=chart.png` | Page treated as an image | Page excluded |
| `asset` with `/chart.png?sig=1%2B2&exp=100#view` | PNG decoded | PNG decoded |
| `asset` with `/download?file=chart.png` serving a PNG | PNG decoded automatically | Manual mapping required |
| Audio and text with the same download URL in `image` | Image, audio and text in the training message | Audio and text only |
| Video and text with the same download URL in `image` | Conversion stopped to prevent image loss | Conversion succeeded with video and text only |

The video result was the same with the first image on row 1 or row 41. Explicit image mapping restored the image in the audio test.

## Method

Local CPU tests on Ubuntu under WSL2 used a loopback server with a real PNG and an HTML response, synthetic audio samples and a generated MP4. The audio test used the repository’s predecoded audio fixture. A separate simulated public HTTP response reproduced the audio result. The checks inspected prepared training messages before model execution.

The preview and decode checks used the base and merge preview. The focused regression tests and mixed-media checks ran on all three revisions. The Windows run covered the detector only. No browser screenshots or GitHub Actions runs were used.

| Revision | Commit |
| --- | --- |
| Main | [6e3db1b45cf80b474211bea03c9783690b0a7453](https://github.com/unslothai/unsloth/commit/6e3db1b45cf80b474211bea03c9783690b0a7453) |
| PR head | [9dbac247249296290e69bf1a56ae214981bdf708](https://github.com/unslothai/unsloth/commit/9dbac247249296290e69bf1a56ae214981bdf708) |
| Merge preview | [16660cec66fabfc52fda011fa7c57f9832e8cdce](https://github.com/unslothai/unsloth/commit/16660cec66fabfc52fda011fa7c57f9832e8cdce) |

The bundle contains setup instructions, dependency versions, probes and recorded output. Its SHA-256 is `bf2dceabc6cf72f8aaf152bf3335e7186d059aafac040cf94646e8e2dfbff7ee`.
