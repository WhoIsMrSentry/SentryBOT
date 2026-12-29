// Minimal stand-in so the plain C++ parts of the firmware (settings, LCD menu) compile on the PC.
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define ARDUINO_ARCH_ESP32 1
#ifndef PI
#define PI 3.14159265358979f
#endif
#define HIGH 1
#define LOW 0
