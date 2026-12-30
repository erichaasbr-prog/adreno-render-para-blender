# Credits

Adreno Render para Blender as a whole is licensed under GPL-3.0-or-later. It contains no third-party source files. It builds on the following work.

## Formulas repeated so that results match

- **Cycles** (Blender Foundation and contributors, Apache-2.0): rules for bounces, Russian roulette, clamping and filter glossy; brick, wave, noise, gradient and checker textures; the spread of area lights. Rewritten for GLSL and Python, simplified in places. Licence text: `LICENSES/Apache-2.0.txt`. <https://projects.blender.org/blender/cycles>
- **Blender** (Blender Foundation and contributors, GPL-2.0-or-later): mix modes, math nodes and random offsets of the noise texture. <https://projects.blender.org/blender/blender>

## Included in the compiled program

- **Rust standard library** (The Rust Project contributors, MIT or Apache-2.0). Licence texts: `LICENSES/MIT.txt`, `LICENSES/Apache-2.0.txt`. <https://www.rust-lang.org>

## Used from the user's Blender, not redistributed

- **Open Image Denoise** (Intel, Apache-2.0), loaded at run time.
- **shaderc** (Google, Apache-2.0), used only to build.

## Published methods

- Burley, "Practical Hash-based Owen Scrambling", JCGT 2020; hash constants by Nathan Vegdahl.
- O'Neill, PCG; Jarzynski and Olano, "Hash Functions for GPU Rendering", JCGT 2020.
- Jenkins, lookup3 (public domain).
- Heitz, "Sampling the GGX Distribution of Visible Normals", JCGT 2018.
- Ureña, Fajardo and King, "An Area-Preserving Parametrization for Spherical Rectangles", EGSR 2013.
- Arvo, "Stratified Sampling of Spherical Triangles", SIGGRAPH 1995.
- Duff et al., "Building an Orthonormal Basis, Revisited", JCGT 2017.
- Meyer et al., octahedral encoding of unit vectors, 2010.
- Narkowicz, filmic curve used in the comparison images.
