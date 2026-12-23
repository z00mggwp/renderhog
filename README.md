> **Note:** This project is no longer actively developed. The code and releases stay available.

# Renderhog

Your render takes 40 minutes. Is it the grass, the glass or the fog?

Renderhog is a Blender add-on that finds out. It renders small pictures of your scene, leaves out one thing at a time, and shows how much time that saves in the real render.

![The Renderhog panel in Blender](docs/window.png)

## Install

1. Take `renderhog-0.1.0.zip` from the [releases](https://github.com/z00mggwp/renderhog/releases). Do not unpack it.
2. Drag it into the window of Blender 4.2 or newer.
3. In the 3D Viewport, press N, open the tab **Renderhog**, and press **Find What Is Slow**.

Esc stops. Your scene stays as it is, and so does your last render: the small pictures go into a slot of their own.

## What it tries

- The largest objects, each left out once
- Lights, if there is more than one
- Materials, each replaced by plain grey
- Fog in the world
- Settings: light bounces, transparent bounces, volume bounces, caustics, motion blur, and raytracing in EEVEE

For what costs a lot, it says what often helps, such as fewer subdivision levels or a real bevel in place of the Bevel node.

## Why not just look at the number of faces?

Because it is often something else. Ten million faces can be quick, and one cube of fog can take 80 % of the time. Renderhog guesses nothing, it takes the time.

Every try is done with few and with many samples. This tells the work before the first ray, which is done once, from the work that grows with every sample. So the numbers are for your resolution and your samples, not for the small picture. In the tests the guess was 12.3, 12.7 and 21.4 seconds, and the real render took 12.2, 12.4 and 21.2.

## Good to know

- The numbers do not add up to 100 %. Light that goes through fog counts for both.
- A floor or a wall that fills the picture always costs time, because the rays have to hit something.
- Adaptive sampling and denoising are off while it measures. With adaptive sampling, your real render is often quicker than the guess.
- The window does not react during each small picture. Close other programs, and do not touch the computer much.
- EEVEE works too, but has been tested much less than Cycles.

## License

GPL-3.0-or-later, like Blender itself.
