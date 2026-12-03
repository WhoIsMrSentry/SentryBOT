#ifndef ROBOT_PERIPHERALS_H
#define ROBOT_PERIPHERALS_H

#include <Arduino.h>
#include "xConfig.h"

// Peripheral wrappers for ESP32-S3 single-board controller
#include "peripherals/xStatusLed.h"
#include "peripherals/xUltrasonic.h"
#include "peripherals/xRfidReader.h"
#include "peripherals/xLcdDisplay.h"
#include "peripherals/xLaserPair.h"
#include "peripherals/xBuzzer.h"
#include "peripherals/xHallEncoder.h"
#if IR_HW_ENABLED
#include "peripherals/xIrKeyReader.h"
#endif
#include "peripherals/xEbyteRadio.h"
#include "peripherals/xDs18b20.h"

extern EbyteRadio g_ebyteRadio;
#endif // ROBOT_PERIPHERALS_H
