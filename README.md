# Adreno Render para Blender

*Adreno Render for Blender*

A path tracing render engine for Blender that runs on the ray tracing hardware of Adreno GPUs (Snapdragon X laptops, Windows on ARM). [Leia em português](LEIA-ME.md).

Cycles has no GPU backend for these laptops, so it renders on the CPU. This add-on brings its own small path tracer, written in Rust and GLSL on top of Vulkan ray queries, and follows Cycles' rules closely enough that scenes made for Cycles look the same.

![Test chart: this engine on the left, Cycles on the right](docs/demo.png)

*Test chart at 200 samples, no denoising. Left: this engine. Right: Cycles on the CPU.*

## Status

Tested **only** on the Adreno X1-45, with Windows 11 and Blender 5.3.1. Other Adreno GPUs with `VK_KHR_ray_query` may work and have not been tried. Reports are welcome.

The interface and messages are in English and Brazilian Portuguese. They follow Blender's language. To use the other one, choose it in Preferences → Add-ons → Adreno Render → Language.

## Install

1. Download `adreno_render-<version>.zip` from Releases and drag it into Blender (or Preferences → Get Extensions → Install from Disk).
2. In the Render tab, choose **Adreno (ray tracing)** as the render engine.
3. Press F12.

It renders final images, animations and command-line jobs. The 3D viewport keeps using EEVEE.

```
blender --background scene.blend --engine ADRENO_RT --render-output C:\out\image --render-frame 1
```

## What it supports

- **Surfaces:** Principled (base colour, metallic, roughness, transmission, emission, alpha, Bump), Diffuse, Glossy, Glass, Emission, Transparent, Translucent mixed with Diffuse or Principled.
- **Textures:** Image (flat and box), Noise, Wave, Brick, Checker, Gradient, Color Ramp, Mix, Math, Mapping, vertex colours, node groups.
- **Lights:** point, spot, sun, area (every shape, with spread), emissive meshes, flat world colour.
- **Camera:** perspective and orthographic, shift, depth of field, render region, transparent film.
- **Denoising:** Open Image Denoise, the copy that ships with Blender.

## What it does not support

- **With a warning, approximated or ignored:** volumes, hair, point clouds, subsurface scattering, coat, sheen, anisotropy, Normal Map, displacement, HDRI worlds (their average colour is used), textures on roughness or metallic, Voronoi and other nodes not listed above, motion blur, panoramic cameras.
- **Without a warning:** only the final image comes out, with no separate passes; textures are resampled to 2048 × 2048.
- **Limits per scene:** 4096 materials, 170 lamps, about 2.8 million triangles.

## Speed

Measured on the Adreno X1-45 with test scenes of 5,000 to 850,000 triangles: 7 to 15 million samples per second. A 1920 × 1200 image of a scene with 45,000 triangles and 384 samples takes 89 seconds from F12 to the saved file, denoising included.

## Privacy and safety

The add-on does not use the network. While rendering, it writes the scene and the image to the temporary folder and deletes them at the end. The GPU work runs in a separate program, so a driver failure does not take Blender down; if the GPU stops, the render restarts once with less work at a time.

## Build

You need Rust for `aarch64-pc-windows-msvc` and Blender 5.3 for ARM64. Nothing else is downloaded: the shader compiler is the one that ships with Blender.

```powershell
.\empacotar.ps1 -blender 'C:\Program Files\Blender Foundation\Blender 5.3'
```

- `motor/shaders`: the seven stages that run on the GPU
- `motor/src`: the program that talks to the Vulkan driver
- `blender`: the add-on, which exports the scene and shows progress
- `testes`: charts compared with Cycles and everyday-use tests; the first lines of each file say how to run it

## Licence

GPL-3.0-or-later; see [LICENSE](LICENSE). There is no warranty. [CREDITS.md](CREDITS.md) lists the methods and code this work builds on.

Adreno, Snapdragon and Qualcomm are trademarks of Qualcomm Incorporated. Blender is a trademark of the Blender Foundation. This is an independent project, not affiliated with, sponsored or endorsed by either. The names only say what it works with.

Developed with the help of an AI assistant (Claude, by Anthropic).
