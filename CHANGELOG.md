# Changelog

## 1.2.0

- The interface and messages are now in English too. They follow Blender's language, and the preferences of the extension can fix one: if your Blender is in English and you want to keep Portuguese, choose it there. Images are the same as in 1.1.0.

## 1.1.0

- 1.4 to 1.6 times faster, measured on six test scenes at the same sample count.
- Less noise at the same sample count: scrambled Sobol points instead of random numbers. Measured on three scenes, the error (variance) falls by 1.1 to 1.5 times.
- If the GPU stops in the middle of a render, the render restarts once with less work at a time.
- Up to 4096 materials per scene (409 before) and larger node trees.
- The program no longer needs the Visual C++ runtime.
- Files left in the temporary folder by a Blender that was killed are removed after two days.

## 1.0.1

- Spread of area lights.

## 1.0.0

- First version.
