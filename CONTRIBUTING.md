# Contributing

- `renderhog/measure.py` does the measuring and knows nothing about the window
- `renderhog/__init__.py` has the panel and the operators
- `tests/scenes.py` builds scenes with one known culprit, which has to be found
- `tests/window.py` presses the button in a real window

```sh
blender -b --factory-startup --python tests/scenes.py -- fog faces even world truth panel
```

Whatever `measure.py` changes in a scene has to be put back before the next `yield`, because the user can stop there. The tests compare the scene before and after.

If Renderhog blames the wrong thing in your scene, please open an issue with the text of the panel and, if you can, the file.
