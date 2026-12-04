[app]
title = Fury Fist
package.name = furyfist
package.domain = org.furyfist
source.dir = .
source.include_exts = py,png,jpg,ogg,wav,ttf
version = 0.1

# Pygame 2 on the SDL2 bootstrap
requirements = python3==3.11.5,hostpython3==3.11.5,pygame
p4a.bootstrap = sdl2

orientation = landscape
fullscreen = 1

android.api = 33
android.minapi = 21
android.archs = arm64-v8a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
